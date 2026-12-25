import argparse
import json
import os
import subprocess

import pytest

from karnabaan import cli, config, db, filters, prepare


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "APPLICATIONS", tmp_path / "apps")
    with db.connect(tmp_path / "t.db") as c:
        yield c


def add(c, **kw):
    job = {"url": "https://jobs.lever.co/x/1", "company": "Acme", "title": "Senior Software Engineer",
           "location": "Pune", "source": "test", "description": "5+ years of software experience in Go."}
    job.update(kw)
    return db.upsert_job(c, job)[0]


def test_canonical_url_strips_tracking():
    assert db.canonical_url("https://x.com/a/?utm_source=li&gh_jid=5#top") == "https://x.com/a?gh_jid=5"
    assert db.canonical_url("https://www.linkedin.com/jobs/view/senior-go-dev-at-acme-4012345678/?trk=x") == \
        "https://www.linkedin.com/jobs/view/4012345678"


def test_same_url_is_not_added_twice(conn):
    a = add(conn)
    b = add(conn, url="https://jobs.lever.co/x/1?utm_source=linkedin")
    assert a == b


def test_cross_portal_duplicate(conn):
    add(conn, url="https://jobs.lever.co/acme/1", company="Acme Technologies Pvt Ltd")
    add(conn, url="https://www.linkedin.com/jobs/view/99", company="Acme")
    filters.run(conn, config.search(), config.companies())
    statuses = [r["status"] for r in conn.execute("SELECT status FROM jobs ORDER BY id")]
    assert statuses == ["qualified", "duplicate"]


def test_services_company_and_location_and_experience(conn):
    add(conn, url="https://a/1", company="Infosys", title="Senior Software Engineer")
    add(conn, url="https://a/2", company="B", title="Senior Software Engineer", location="Remote - US")
    add(conn, url="https://a/3", company="C", title="Senior Software Engineer", description="10+ years of experience")
    add(conn, url="https://a/4", company="D", title="Senior Software Engineer", location="Mumbai")
    filters.run(conn, config.search(), config.companies())
    reasons = [r["status_reason"] for r in conn.execute("SELECT status_reason FROM jobs ORDER BY id")]
    assert "services" in reasons[0]
    assert "remote but limited" in reasons[1]
    assert "needs 10+ years" in reasons[2]
    assert "not Pune" in reasons[3]


def test_already_applied_history(conn):
    conn.execute("INSERT INTO applied_history(company,title) VALUES('Acme','Senior Software Engineer')")
    add(conn)
    filters.run(conn, config.search(), config.companies())
    assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "already_applied"


def test_score_import_respects_cutoff_and_company_type(conn):
    a = add(conn, url="https://a/1")
    b = add(conn, url="https://a/2", title="Backend Engineer")
    c = add(conn, url="https://a/3", title="SDE III")
    base = {"breakdown": {}, "missing_skills": [], "location_verdict": "eligible", "rationale": ""}
    assert cli._apply_score(conn, a, {**base, "score": 80, "company_type": "product"}, 75) == "shortlisted"
    assert cli._apply_score(conn, b, {**base, "score": 74, "company_type": "product"}, 75) == "scored_low"
    assert cli._apply_score(conn, c, {**base, "score": 90, "company_type": "services"}, 75) == "scored_low"


def test_submit_requires_approval(conn, monkeypatch):
    jid = add(conn)
    conn.commit()
    with pytest.raises(SystemExit):
        cli.cmd_status(argparse.Namespace(id=jid, status="submitted", note=None, recruiter=None,
                                          follow_up=None, external=False))


def test_pack_never_fills_unknowns(conn, tmp_path):
    jid = add(conn)
    row = db.get_job(conn, jid)
    profile = config.profile()
    pack = prepare.write_pack(row, profile, {"focus": "backend"}, None)
    data = json.loads(pack["answers_path"].read_text())
    for key in pack["needs_user_input"]:
        assert data["answers"][key] == config.NEEDS_INPUT
    assert data["answers"]["email"] == profile["candidate"]["email"]


def test_referral_thread_lifecycle(conn):
    from karnabaan import referrals
    jid = add(conn)
    cid, new = referrals.add_contact(conn, {"name": "Asha Rao", "company": "Acme Pvt Ltd", "relation": "college",
                                            "linkedin_url": "https://in.linkedin.com/in/Asha-Rao/?trk=x"})
    assert new
    # Same person via another LinkedIn URL form is not added twice.
    assert referrals.add_contact(conn, {"name": "Asha", "linkedin_url": "https://www.linkedin.com/in/asha-rao"}) == (cid, False)
    assert [c["id"] for c in referrals.contacts_at(conn, "acme")] == [cid]
    oid, _ = referrals.link(conn, jid, cid)
    o = referrals.get(conn, oid)
    assert o["status"] == "to_contact" and o["next_follow_up"] == db.today()
    assert "Asha" in o["connect_message"] and "Acme" in o["connect_message"] and len(o["connect_message"]) <= 300
    assert "{" not in o["ask_message"]
    o = referrals.update(conn, oid, "asked")
    assert o["next_follow_up"] > db.today() and o["sent_at"]
    o = referrals.update(conn, oid, followed_up=True)
    assert o["follow_ups"] == 1 and o["status"] == "asked"
    o = referrals.update(conn, oid, followed_up=True)
    assert o["status"] == "no_response" and o["next_follow_up"] is None
    with pytest.raises(ValueError):
        referrals.update(conn, oid, "bogus")


def test_application_follow_up_reschedules(conn):
    from karnabaan import referrals
    jid = add(conn)
    nxt = referrals.mark_application_followed_up(conn, jid, "pinged recruiter")
    assert db.get_job(conn, jid)["follow_up_date"] == nxt > db.today()
    assert conn.execute("SELECT COUNT(*) FROM events WHERE job_id=? AND action='followed_up'", (jid,)).fetchone()[0] == 1


def test_ingest_portal_rows(conn, tmp_path, monkeypatch):
    rows = [
        {"url": "https://www.naukri.com/job-listings-golang-dev-acme-pune-5-to-9-years-123?src=directSearch",
         "company": "Acme Cloud", "title": "Senior Golang Developer", "location": "Pune",
         "experience": "5-9 Yrs", "staffing": False, "source": "naukri"},
        {"url": "https://www.naukri.com/job-listings-golang-dev-x-pune-5-to-9-years-124", "company": "Talent Co",
         "title": "Golang Developer", "location": "Pune", "experience": "5-10 Yrs", "staffing": True, "source": "naukri"},
        {"url": "https://wellfound.com/jobs/1-backend", "company": "Tiny", "title": "Backend Engineer",
         "location": "Bengaluru", "exp_min": 3, "compensation": "₹5L – ₹8L", "source": "wellfound"},
    ]
    f = tmp_path / "page.txt"
    f.write_text("Title: x\n---\nKBJSON" + json.dumps(rows) + "KBEND")
    cli.main(["ingest", str(f)])
    cli.main(["filter"])
    got = {r["company"]: r for r in conn.execute("SELECT * FROM jobs")}
    assert got["Acme Cloud"]["status"] == "qualified" and got["Acme Cloud"]["exp_min"] == 5
    assert "?src" not in got["Acme Cloud"]["url"]
    assert got["Talent Co"]["status"] == "filtered_out" and "staffing" in got["Talent Co"]["status_reason"]
    assert got["Tiny"]["status"] == "filtered_out" and "pay" in got["Tiny"]["status_reason"]


def test_remote_board_locations_open_to_india():
    from karnabaan import sources
    s = config.search()
    loc = sources._remote_location
    assert loc([]) == "Remote (Worldwide)"
    assert loc(["India"]) == "Remote (India)"
    assert loc(["Brazil", "India", "Kenya"]) == "Remote (India + 2 other countries)"
    assert filters.location_ok(loc(["India", "Mexico"]), None, s)[0]
    assert filters.location_ok(loc([]), None, s)[0]
    assert filters.location_ok(loc(["LATAM", "Europe", "USA", "APAC"]), None, s)[0]
    assert not filters.location_ok(loc(["USA", "Canada"]), None, s)[0]
    assert not filters.location_ok(loc(["Europe"]), None, s)[0]


@pytest.mark.skipif(os.name != "nt", reason="only Windows falls back to building PDFs on GitHub")
@pytest.mark.parametrize("outcome,works", [(OSError("blocked"), False), (3221225781, False), (0, True)])
def test_unusable_tectonic_is_detected(outcome, works, tmp_path, monkeypatch):
    from karnabaan import tailor

    def run(*args, **kw):
        if isinstance(outcome, OSError):
            raise outcome
        return subprocess.CompletedProcess(args, outcome)
    engine = tmp_path / "tectonic.exe"
    engine.touch()
    monkeypatch.setattr(tailor, "engine_path", lambda: engine)
    monkeypatch.setattr(tailor.subprocess, "run", run)
    tailor.engine_runs.cache_clear()
    try:
        assert tailor.engine_runs() is works
    finally:
        tailor.engine_runs.cache_clear()
