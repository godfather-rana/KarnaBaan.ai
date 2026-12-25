"""KarnaBaan command line. Run `./kb --help`."""
from __future__ import annotations

import argparse
import csv
import re
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from . import config, db, filters, prepare, referrals, sources, sync, tracker

MIN_JD_CHARS = 400


def _print_job(r: Any) -> None:
    score = f"{r['score']:>3}" if r["score"] is not None else "  -"
    print(f"[{r['id']:>4}] {score}  {r['status']:<17} {r['company'][:22]:<22} {r['title'][:55]:<55} {(r['location'] or '')[:30]}")


def cmd_discover(a: argparse.Namespace) -> None:
    jobs: list[dict[str, Any]] = []
    errors: list[str] = []
    if not a.no_boards:
        found, errors = sources.fetch_boards(config.companies().get("boards", {}))
        jobs += found
        print(f"Employer boards: {len(found)} postings")
    if not getattr(a, "no_remote", False):
        found, errs = sources.fetch_remote_boards(config.search().get("remote_boards", {}))
        jobs += found
        errors += errs
        print(f"Remote-job boards: {len(found)} postings")
    if not a.no_career_ops:
        co = sources.career_ops_scan()
        jobs += co
        print(f"career-ops scan file: {len(co)} postings")
    added = 0
    with db.connect() as conn:
        for j in jobs:
            if j.get("url"):
                _, inserted = db.upsert_job(conn, j)
                added += inserted
        db.log(conn, None, "discover", {"fetched": len(jobs), "added": added, "errors": errors})
    print(f"New jobs: {added}")
    for e in errors:
        print(f"  warning: {e}")


def _read_jd(a: argparse.Namespace) -> str | None:
    if a.jd_file == "-":
        return sys.stdin.read()
    if a.jd_file:
        return Path(a.jd_file).read_text(encoding="utf-8")
    return None


def cmd_add(a: argparse.Namespace) -> None:
    job = {"url": a.url, "company": a.company, "title": a.title, "location": a.location or "",
           "source": a.source, "posted_at": a.posted, "description": _read_jd(a), "recruiter": a.recruiter}
    with db.connect() as conn:
        job_id, inserted = db.upsert_job(conn, job)
    print(f"{'Added' if inserted else 'Already tracked'}: job {job_id}")


def cmd_add_json(a: argparse.Namespace) -> None:
    items = json.loads(Path(a.file).read_text(encoding="utf-8"))
    added = 0
    with db.connect() as conn:
        for j in items:
            _, inserted = db.upsert_job(conn, j)
            added += inserted
    print(f"Added {added} of {len(items)}")


def cmd_filter(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        counts = filters.run(conn, config.search(), config.companies())
    print("Filter results:", counts or "nothing new")


def _fill_missing_jds(conn: Any, rows: list[Any]) -> None:
    for r in rows:
        if r["description"] and len(r["description"]) > 1500:
            continue
        jd = sources.fetch_description(r["url"])
        if jd:
            conn.execute("UPDATE jobs SET description=? WHERE id=?", (jd, r["id"]))


def _apply_score(conn: Any, job_id: int, result: dict[str, Any], cutoff: int) -> str:
    score = int(result["score"])
    eligible = result.get("location_verdict") != "ineligible" and result.get("company_type") in ("product", "unclear")
    status = "shortlisted" if score >= cutoff and eligible else "scored_low"
    reason = result.get("rationale", "")
    if score >= cutoff and not eligible:
        reason = f"score {score} but {result.get('company_type')} company / location {result.get('location_verdict')}"
    db.set_status(conn, job_id, status, reason, score=score, score_json=json.dumps(result),
                  missing_skills=json.dumps(result.get("missing_skills", [])),
                  company_type=result.get("company_type"))
    return status


def cmd_score(a: argparse.Namespace) -> None:
    cutoff = config.search().get("min_match_score", 75)
    with db.connect() as conn:
        if a.import_file:
            results = json.loads(Path(a.import_file).read_text(encoding="utf-8"))
            for item in results:
                status = _apply_score(conn, int(item["job_id"]), item, cutoff)
                print(f"job {item['job_id']}: {item['score']} → {status}")
            return
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status='qualified' ORDER BY COALESCE(posted_at,'') DESC, id DESC LIMIT ?",
            (a.limit,)).fetchall()
        if not rows:
            print("No qualified jobs waiting for a score.")
            return
        _fill_missing_jds(conn, rows)
        conn.commit()
        rows = [db.get_job(conn, r["id"]) for r in rows]
        if a.export_file:
            out = [{"job_id": r["id"], "company": r["company"], "title": r["title"], "location": r["location"],
                    "url": r["url"], "posted_at": r["posted_at"], "description": r["description"]} for r in rows]
            Path(a.export_file).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Wrote {len(out)} jobs to {a.export_file}. Score them with the rubric in karnabaan/llm.py "
                  f"(SCORE_SCHEMA) and load with: ./kb score --import <file>")
            return
        from . import llm  # imported here so the rest of the CLI works without API credentials
        profile = config.profile()
        for r in rows:
            if len(r["description"] or "") < MIN_JD_CHARS:
                conn.execute("UPDATE jobs SET status_reason=? WHERE id=?",
                             ("no full job description yet: open the posting and run ./kb set-jd", r["id"]))
                print(f"[{r['id']}] skipped: no job description ({r['company']} — {r['title']})")
                continue
            try:
                result = llm.score_job(profile, r)
            except Exception as e:
                print(f"job {r['id']}: scoring failed: {e}")
                continue
            status = _apply_score(conn, r["id"], result, cutoff)
            conn.commit()
            print(f"[{r['id']}] {result['score']:>3} {status:<12} {r['company']} — {r['title']}")


def cmd_set_jd(a: argparse.Namespace) -> None:
    jd = _read_jd(a)
    m = re.search(r"KBJD(.*?)KBEND", jd or "", re.S)
    if m:  # output of karnabaan/portals/jd.js
        page = json.loads(m.group(1))
        jd = page["text"]
        if page.get("applied"):
            print("Note: the page says you already applied. If so: ./kb status "
                  f"{a.id} already_applied --note 'portal shows applied'")
    if not jd:
        raise SystemExit("Pass --jd-file <file> or --jd-file - (stdin)")
    with db.connect() as conn:
        db.get_job(conn, a.id)
        conn.execute("UPDATE jobs SET description=?, updated_at=? WHERE id=?", (jd, db.now(), a.id))
        exp_min, exp_max, exp_text = filters.experience_range(jd)
        if exp_min is not None:  # otherwise keep what the portal stated
            conn.execute("UPDATE jobs SET exp_min=?, exp_max=?, experience_text=? WHERE id=?", (exp_min, exp_max, exp_text, a.id))
            ok, why = filters.experience_ok(exp_min, exp_max, config.search())
            r = db.get_job(conn, a.id)
            if not ok and r["status"] == "qualified":
                db.set_status(conn, a.id, "filtered_out", why)
                print(f"Job {a.id} filtered out: {why}")
        db.log(conn, a.id, "set_jd", {"chars": len(jd)})
    print(f"Saved {len(jd)} characters for job {a.id}")


def cmd_list(a: argparse.Namespace) -> None:
    where, args = ["1=1"], []
    if a.status:
        where.append(f"status IN ({','.join('?' * len(a.status))})")
        args += a.status
    if a.min_score is not None:
        where.append("score >= ?")
        args.append(a.min_score)
    with db.connect() as conn:
        rows = conn.execute(f"SELECT * FROM jobs WHERE {' AND '.join(where)} ORDER BY COALESCE(score,-1) DESC, id DESC LIMIT ?",
                            (*args, a.limit)).fetchall()
    for r in rows:
        _print_job(r)
    print(f"{len(rows)} jobs")


def cmd_show(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        events = conn.execute("SELECT at, action, detail FROM events WHERE job_id=? ORDER BY id", (a.id,)).fetchall()
    for key in r.keys():
        if key == "description":
            continue
        if key == "score_json" and r[key]:
            print(f"{key}: {json.dumps(json.loads(r[key]), indent=2)}")
        elif r[key] is not None:
            print(f"{key}: {r[key]}")
    if a.jd:
        print("\n--- description ---\n" + (r["description"] or "(none)"))
    print("\n--- history ---")
    for e in events:
        print(f"{e['at']}  {e['action']}  {e['detail'] or ''}")


def cmd_prepare(a: argparse.Namespace) -> None:
    profile = config.profile()
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        if r["status"] not in ("shortlisted", "prepared") and not a.force:
            raise SystemExit(f"Job {a.id} is '{r['status']}'. Only shortlisted jobs are prepared (use --force to override).")
        if not r["description"] or len(r["description"]) < 1500:
            jd = sources.fetch_description(r["url"])
            if jd:
                conn.execute("UPDATE jobs SET description=? WHERE id=?", (jd, a.id))
                conn.commit()
                r = db.get_job(conn, a.id)
        score = json.loads(r["score_json"]) if r["score_json"] else None
        drafted = None
        if a.draft_file:
            drafted = json.loads(Path(a.draft_file).read_text(encoding="utf-8"))
        elif not a.no_llm:
            from . import llm
            drafted = llm.prepare_job(profile, r, score)
        pack = prepare.write_pack(r, profile, score, drafted)
        db.set_status(conn, a.id, "prepared", f"pack in {pack['folder'].relative_to(config.ROOT)}",
                      resume_version=pack["resume_version"],
                      cover_letter_path=pack["cover_path"].relative_to(config.ROOT).as_posix() if pack["cover_path"] else None,
                      answers_path=pack["answers_path"].relative_to(config.ROOT).as_posix())
    print(f"Prepared {pack['folder']}")
    if pack["needs_user_input"]:
        print("Needs your input before any form asks for it: " + ", ".join(pack["needs_user_input"]))


def cmd_tailor(a: argparse.Namespace) -> None:
    from . import llm, tailor
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        if r["status"] not in ("prepared", "awaiting_approval", "approved") and not a.force:
            raise SystemExit(f"Job {a.id} is '{r['status']}'. Run ./kb prepare {a.id} first.")
        score = json.loads(r["score_json"]) if r["score_json"] else None
        master = tailor.master_tex()
        plan = json.loads(Path(a.plan_file).read_text()) if a.plan_file else llm.tailor_plan(tailor.parse(master), r, score)
        out = tailor.tailor(r, config.profile(), plan)
        cover_pdf = tailor.build_cover_pdf(r, config.profile())
        rel_pdf = out["pdf"].relative_to(config.ROOT).as_posix()
        conn.execute("UPDATE jobs SET resume_path=?, resume_version=?, updated_at=? WHERE id=?",
                     (rel_pdf, out["version"], db.now(), a.id))
        db.log(conn, a.id, "tailored", {"pdf": rel_pdf, "why": plan.get("why"), "summary_rejected": out["summary_problems"]})
    print(f"Tailored resume: {out['pdf']}")
    if cover_pdf:
        print(f"Cover letter PDF: {cover_pdf}")
    if out["summary_problems"]:
        print("Summary kept as in master because: " + "; ".join(out["summary_problems"]))
    print(f"Emphasis: {plan.get('why')}")
    print(f"One page: layout steps {len(out['layout'])}" + (f"; dropped to fit: {', '.join(out['dropped'])}" if out["dropped"] else "; no content dropped"))


def cmd_cover(a: argparse.Namespace) -> None:
    from . import tailor
    with db.connect() as conn:
        pdf = tailor.build_cover_pdf(db.get_job(conn, a.id), config.profile())
    print(f"Cover letter PDF: {pdf}" if pdf else "No cover letter for this job yet; run ./kb prepare first.")


def cmd_publish(a: argparse.Namespace) -> None:
    from . import tailor
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        score = json.loads(r["score_json"]) if r["score_json"] else None
        out = tailor.publish(r, score)
        conn.execute("UPDATE jobs SET resume_url=?, repo_folder=?, updated_at=? WHERE id=?",
                     (out["url"], out["folder"], db.now(), a.id))
        db.log(conn, a.id, "published", out)
    print(f"Pushed {out['folder']}\n{out['url']}")


def cmd_dashboard(a: argparse.Namespace) -> None:
    from . import dashboard
    dashboard.serve(a.port)


def cmd_status(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        fields: dict[str, Any] = {}
        if a.status == "submitted":
            if r["status"] != "approved" and not a.external:
                raise SystemExit("A job is marked submitted only after `./kb approve` records your approval "
                                 "(or pass --external if you submitted it yourself).")
            fields["submitted_at"] = db.now()
            fields["follow_up_date"] = a.follow_up or (dt.date.today() + dt.timedelta(days=7)).isoformat()
        elif a.follow_up:
            fields["follow_up_date"] = a.follow_up
        if a.recruiter:
            fields["recruiter"] = a.recruiter
        if a.note:
            fields["notes"] = ((r["notes"] + "\n") if r["notes"] else "") + a.note
        db.set_status(conn, a.id, a.status, a.note, **fields)
    print(f"Job {a.id} → {a.status}")


def cmd_approve(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        r = db.get_job(conn, a.id)
        if r["status"] != "awaiting_approval":
            raise SystemExit(f"Job {a.id} is '{r['status']}', not awaiting_approval.")
        db.set_status(conn, a.id, "approved", a.note or "approved by Ameet in chat", approved_at=db.now())
    print(f"Job {a.id} approved. Click Submit, read the confirmation, then: ./kb status {a.id} submitted")


def cmd_import_applied(a: argparse.Namespace) -> None:
    with open(a.file, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with db.connect() as conn:
        for row in rows:
            conn.execute("INSERT INTO applied_history(company,title,url,applied_on,source) VALUES(?,?,?,?,?)",
                         (row.get("company"), row.get("title"), row.get("url"), row.get("applied_on"), row.get("source") or a.source))
    print(f"Imported {len(rows)} past applications. They are excluded on the next filter run.")


def _parse_repo_jd(folder: Path) -> dict[str, Any] | None:
    import re
    jd = folder / "jd.md"
    m = re.search(r"(\d{4}-\d{2}(?:-\d{2})?)$", folder.name)
    row = {"applied_on": m.group(1) if m else None, "urls": [], "company": None, "title": None}
    if jd.exists():
        text = jd.read_text(encoding="utf-8", errors="ignore")
        head = re.search(r"^#\s*(.+)$", text, re.M)
        if head:
            parts = [x.strip() for x in re.split(r"\s+[-–—|]\s+", head.group(1), maxsplit=1)]
            row["company"] = parts[0]
            row["title"] = parts[1] if len(parts) > 1 else None
        for u in re.findall(r"^-\s*URL:\s*(\S+)", text, re.M):
            row["urls"].append(u)
        for lid in re.findall(r"LinkedIn[^\n]*?\b(\d{10})\b", text[:1500]):
            row["urls"].append(f"https://www.linkedin.com/jobs/view/{lid}")
    if not row["company"]:
        bits = folder.name.split("-")
        row["company"], row["title"] = bits[0], " ".join(bits[1:-3] if m else bits[1:])
    return row


def cmd_import_resume_repo(a: argparse.Namespace) -> None:
    root = Path(a.path) / "applications"
    n = 0
    with db.connect() as conn:
        conn.execute("DELETE FROM applied_history WHERE source='resume-repo'")
        for folder in sorted(root.glob("*/*")):
            if not folder.is_dir() or folder.name.startswith("_"):
                continue
            row = _parse_repo_jd(folder)
            for url in row["urls"] or [None]:
                conn.execute("INSERT INTO applied_history(company,title,url,applied_on,source) VALUES(?,?,?,?,?)",
                             (row["company"], row["title"], url, row["applied_on"], "resume-repo"))
            n += 1
    print(f"Imported {n} earlier tailored applications from {root}")


def cmd_export(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        path = tracker.export_xlsx(conn)
    print(f"Wrote {path}")


def cmd_summary(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        text, path = tracker.daily_summary(conn, a.date)
    print(text)
    print(f"(saved to {path})")


def cmd_check(a: argparse.Namespace) -> None:
    missing = config.missing_profile_fields()
    resumes = config.profile().get("resumes", [])
    for r in resumes:
        p = config.ROOT / r["path"]
        print(f"resume {r['id']}: {'ok' if p.exists() else 'MISSING ' + str(p)}")
    print("Profile fields still NEEDS_USER_INPUT:" if missing else "Profile complete.")
    for m in missing:
        print(f"  - {m}")


def cmd_daily(a: argparse.Namespace) -> None:
    cmd_discover(argparse.Namespace(no_boards=False, no_career_ops=False, no_remote=False))
    cmd_filter(a)
    if a.export_scores:
        cmd_score(argparse.Namespace(limit=a.limit, export_file=a.export_scores, import_file=None))
        return
    if not a.no_score:
        cmd_score(argparse.Namespace(limit=a.limit, export_file=None, import_file=None))
    cmd_export(a)
    cmd_summary(argparse.Namespace(date=None))


# ---------------------------------------------------------------- referrals & follow-ups

def _contact_args(a: argparse.Namespace) -> dict[str, Any]:
    return {"name": a.name, "company": a.company, "title": a.title, "linkedin_url": a.linkedin,
            "email": a.email, "relation": a.relation, "relation_detail": a.detail, "notes": a.note}


def cmd_contact_add(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        company = a.company
        if a.job and not company:
            company = db.get_job(conn, a.job)["company"]
        cid, new = referrals.add_contact(conn, {**_contact_args(a), "company": company})
        print(f"Contact {cid} {'added' if new else 'already known'}: {a.name}")
        if a.job:
            oid, _ = referrals.link(conn, a.job, cid)
            print(f"Outreach {oid} for job {a.job}. Messages: ./kb referral show {oid}")


def cmd_contact_add_json(a: argparse.Namespace) -> None:
    """[{name, company, title, linkedin_url, relation, relation_detail, job_id}] from a portal search."""
    items = json.loads(Path(a.file).read_text(encoding="utf-8"))
    added = linked = 0
    with db.connect() as conn:
        for c in items:
            cid, new = referrals.add_contact(conn, c)
            added += new
            if c.get("job_id"):
                linked += referrals.link(conn, int(c["job_id"]), cid)[1]
    print(f"{added} new contacts, {linked} new outreach threads ({len(items)} in file)")


def cmd_contact_list(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        if a.company:
            rows = referrals.contacts_at(conn, a.company)
        else:
            referrals.ensure(conn)
            rows = conn.execute("SELECT * FROM contacts ORDER BY company, name").fetchall()
    for r in rows:
        print(f"[{r['id']}] {r['name']} · {r['title'] or ''} @ {r['company'] or '?'} · {r['relation']}"
              f"{' (' + r['relation_detail'] + ')' if r['relation_detail'] else ''}  {r['linkedin_url'] or ''}")
    print(f"{len(rows)} contacts")


def cmd_referral_list(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        rows = referrals.rows(conn, a.job, due_only=a.due)
    for o in rows:
        if a.open and o["status"] not in referrals.OPEN:
            continue
        due = f" · due {o['next_follow_up']}" if o["next_follow_up"] else ""
        print(f"[{o['id']}] {o['status']:<12} {o['name']} ({o['relation']}) → job {o['job_id']} "
              f"{o['company']} — {o['job_title']}{due}\n      next: {referrals.next_action(o)}")
    print(f"{len(rows)} outreach threads")


def cmd_referral_show(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        o = next((r for r in referrals.rows(conn) if r["id"] == a.id), None)
    if not o:
        raise SystemExit(f"No outreach with id {a.id}")
    print(f"{o['name']} · {o['contact_title'] or ''} @ {o['contact_company'] or o['company']} · {o['relation']}")
    print(f"LinkedIn: {o['linkedin_url'] or '-'}\nJob {o['job_id']}: {o['company']} — {o['job_title']}")
    print(f"Status: {o['status']} · next: {referrals.next_action(o)} · follow-up {o['next_follow_up'] or '-'}\n")
    for key in ("connect_message", "ask_message", "follow_up_message"):
        print(f"--- {key.replace('_message', '')} ({len(o[key] or '')} chars)\n{o[key] or ''}\n")


def cmd_referral_draft(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        o = referrals.get(conn, a.id)
        if not a.llm:
            referrals.redraft(conn, a.id)
        else:
            from . import llm
            job = db.get_job(conn, o["job_id"])
            contact = conn.execute("SELECT * FROM contacts WHERE id=?", (o["contact_id"],)).fetchone()
            shared = {"college": f"both studied at {referrals.settings()['networks']['college']['school']}",
                      "druva": "both worked at Druva"}.get(contact["relation"], "no shared connection")
            if contact["relation_detail"]:
                shared += f" ({contact['relation_detail']})"
            msgs = llm.referral_messages(config.profile(), job, contact, shared)
            links = {"{job_url}": job["url"] or "", "{resume_url}": job["resume_url"] or "(resume link)"}
            for k, v in list(msgs.items()):
                for ph, real in links.items():
                    v = v.replace(ph, real)
                msgs[k] = v
            if len(msgs["connect"]) > 300:
                msgs["connect"] = msgs["connect"][:297].rsplit(" ", 1)[0] + "…"
            referrals.redraft(conn, a.id, msgs)
    cmd_referral_show(a)


def cmd_referral_status(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        o = referrals.update(conn, a.id, None if a.status == "nudged" else a.status,
                             notes=a.note, next_follow_up=a.follow_up, followed_up=a.status == "nudged")
    print(f"Outreach {a.id} → {o['status']} · next follow-up {o['next_follow_up'] or '-'}")


def cmd_followups(a: argparse.Namespace) -> None:
    today = db.today()
    with db.connect() as conn:
        apps = conn.execute("SELECT * FROM jobs WHERE follow_up_date IS NOT NULL AND follow_up_date<=? "
                            "AND status IN ('submitted','interviewing') ORDER BY follow_up_date", (today,)).fetchall()
        outs = [o for o in referrals.rows(conn, due_only=True) if o["status"] in referrals.OPEN]
    print(f"Applications to follow up ({len(apps)}):")
    for r in apps:
        print(f"  [{r['id']}] {r['company']} — {r['title']} · due {r['follow_up_date']} · {r['recruiter'] or 'no contact yet'}")
    print(f"\nReferral threads to act on ({len(outs)}):")
    for o in outs:
        print(f"  [{o['id']}] {o['name']} ({o['relation']}) · {o['company']} · {o['status']} → {referrals.next_action(o)}")
    if apps:
        print("\nAfter following up on an application: ./kb followed-up <job id> --note '...'")


def cmd_followed_up(a: argparse.Namespace) -> None:
    with db.connect() as conn:
        db.get_job(conn, a.id)
        nxt = referrals.mark_application_followed_up(conn, a.id, a.note)
    print(f"Job {a.id}: follow-up logged, next one {nxt}")


# ---------------------------------------------------------------- portals (Naukri, Wellfound, Instahyre, Hirist)

def _kbjson_rows(text: str) -> list[dict[str, Any]]:
    chunks = re.findall(r"KBJSON(.*?)KBEND", text, re.S)
    if not chunks:
        stripped = text.strip()
        return json.loads(stripped) if stripped.startswith("[") else []
    rows: list[dict[str, Any]] = []
    for c in chunks:
        rows += json.loads(c)
    return rows


def _num_or_none(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def cmd_ingest(a: argparse.Namespace) -> None:
    """Load jobs a portal extractor (karnabaan/portals/*.js) wrote into the page."""
    text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
    rows = _kbjson_rows(text)
    new = known = 0
    with db.connect() as conn:
        for r in rows:
            if not r.get("url") or not r.get("title"):
                continue
            desc = sources.clean_html(r.get("description")) if r.get("description") else None
            job_id, inserted = db.upsert_job(conn, {
                "url": r["url"], "company": r.get("company") or "", "title": r["title"],
                "location": r.get("location") or "", "source": r.get("source") or a.source,
                "posted_at": r.get("posted_at"), "description": desc})
            if not inserted:
                known += 1
                continue
            new += 1
            notes = []
            if r.get("may_know"):
                notes.append(f"{r['source']}: {r['may_know']} people you may know there")
            if r.get("compensation"):
                notes.append(f"compensation: {r['compensation']}")
            if r.get("external_apply"):
                notes.append("applies on the company site")
            if r.get("portal_status"):
                notes.append(f"portal status: {r['portal_status']}")
            lo, hi = _num_or_none(r.get("exp_min")), _num_or_none(r.get("exp_max"))
            m = re.search(r"(\d+)\s*(?:-|to)\s*(\d+)", r.get("experience") or "")
            if lo is None and m:
                lo, hi = float(m.group(1)), float(m.group(2))
            conn.execute(
                "UPDATE jobs SET exp_min=?, exp_max=?, experience_text=?, company_type=?, notes=? WHERE id=?",
                (lo, hi,
                 r.get("experience") or None, "staffing_agency" if r.get("staffing") else None,
                 "; ".join(notes) or None, job_id))
    print(f"{new} new, {known} already tracked ({len(rows)} rows). Next: ./kb filter && ./kb need-jd")


def cmd_need_jd(a: argparse.Namespace) -> None:
    """Qualified jobs still missing a full description: open each, then ./kb set-jd."""
    with db.connect() as conn:
        sql = "SELECT * FROM jobs WHERE status='qualified' AND length(COALESCE(description,''))<?"
        args: list[Any] = [MIN_JD_CHARS]
        if a.source:
            sql += " AND source=?"
            args.append(a.source)
        rows = conn.execute(sql + " ORDER BY id", args).fetchall()
    for r in rows:
        print(f"[{r['id']}] {r['source']} · {r['company']} — {r['title']}\n      {r['url']}")
    print(f"{len(rows)} jobs need a description")


def cmd_sync(a: argparse.Namespace) -> None:
    try:
        if a.setup or a.first_upload:
            result = sync.setup(a.first_upload)
        else:
            result = sync.keep(a.keep) if a.keep else sync.now()
    except sync.SyncError as e:
        raise SystemExit(f"Sync: {e}")
    print(f"Sync: {result}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="kb", description="KarnaBaan job pipeline. Nothing here clicks Submit.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("discover", help="pull jobs from employer boards, remote-job boards and the career-ops scan")
    s.add_argument("--no-boards", action="store_true")
    s.add_argument("--no-career-ops", action="store_true")
    s.add_argument("--no-remote", action="store_true", help="skip Himalayas, Remotive and Remote OK")
    s.set_defaults(fn=cmd_discover)

    s = sub.add_parser("add", help="add one job found on a portal (LinkedIn, Naukri, ...)")
    s.add_argument("--url", required=True)
    s.add_argument("--company", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--location")
    s.add_argument("--source", default="manual")
    s.add_argument("--posted", help="YYYY-MM-DD")
    s.add_argument("--recruiter")
    s.add_argument("--jd-file", help="file with the full job description, or - for stdin")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("add-json", help="add many jobs from a JSON list of {url, company, title, location, source, posted_at, description}")
    s.add_argument("file")
    s.set_defaults(fn=cmd_add_json)

    s = sub.add_parser("set-jd", help="store the full job description for a job (read from a portal page)")
    s.add_argument("id", type=int)
    s.add_argument("--jd-file", required=True, help="file, or - for stdin")
    s.set_defaults(fn=cmd_set_jd)

    s = sub.add_parser("filter", help="apply hard rules to new jobs")
    s.set_defaults(fn=cmd_filter)

    s = sub.add_parser("score", help="score qualified jobs with Claude")
    s.add_argument("--limit", type=int, default=60)
    s.add_argument("--export", dest="export_file", help="write jobs to score to a JSON file instead of calling the API")
    s.add_argument("--import", dest="import_file", help="load scores written for an exported file")
    s.set_defaults(fn=cmd_score)

    s = sub.add_parser("list", help="list jobs")
    s.add_argument("--status", nargs="*")
    s.add_argument("--min-score", type=int)
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="show one job")
    s.add_argument("id", type=int)
    s.add_argument("--jd", action="store_true", help="include the description")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("prepare", help="write cover letter and answers for a shortlisted job")
    s.add_argument("id", type=int)
    s.add_argument("--no-llm", action="store_true", help="standard answers only, no cover letter")
    s.add_argument("--draft-file", help="use a draft JSON written in-session instead of calling the API")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_prepare)

    s = sub.add_parser("tailor", help="build a tailored resume PDF from the master LaTeX (facts unchanged)")
    s.add_argument("id", type=int)
    s.add_argument("--plan-file", help="use a tailoring plan JSON written in-session instead of calling the API")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_tailor)

    s = sub.add_parser("cover", help="build the one-page cover letter PDF from cover_letter.md")
    s.add_argument("id", type=int)
    s.set_defaults(fn=cmd_cover)

    s = sub.add_parser("publish", help="push the tailored resume, JD, cover letter and notes to the resume repo")
    s.add_argument("id", type=int)
    s.set_defaults(fn=cmd_publish)

    s = sub.add_parser("dashboard", help="local tracker dashboard with resume downloads")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(fn=cmd_dashboard)

    s = sub.add_parser("status", help="set a job's status")
    s.add_argument("id", type=int)
    s.add_argument("status", choices=db.STATUSES)
    s.add_argument("--note")
    s.add_argument("--recruiter")
    s.add_argument("--follow-up", help="YYYY-MM-DD")
    s.add_argument("--external", action="store_true", help="you submitted this yourself outside the pipeline")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("approve", help="record Ameet's approval to submit one filled application")
    s.add_argument("id", type=int)
    s.add_argument("--note")
    s.set_defaults(fn=cmd_approve)

    s = sub.add_parser("import-applied", help="import past applications (CSV: company,title,url,applied_on,source)")
    s.add_argument("file")
    s.add_argument("--source", default="history")
    s.set_defaults(fn=cmd_import_applied)

    s = sub.add_parser("import-resume-repo", help="treat every applications/*/* folder in the resume repo as already applied")
    s.add_argument("path")
    s.set_defaults(fn=cmd_import_resume_repo)

    s = sub.add_parser("export", help=f"write {config.TRACKER_XLSX.relative_to(config.ROOT)}")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("summary", help="daily summary")
    s.add_argument("--date")
    s.set_defaults(fn=cmd_summary)

    s = sub.add_parser("check", help="list profile fields that still need your input")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("daily", help="discover → filter → score → export → summary")
    s.add_argument("--limit", type=int, default=60)
    s.add_argument("--no-score", action="store_true")
    s.add_argument("--export-scores", help="instead of API scoring, write jobs to this file for in-session scoring")
    s.set_defaults(fn=cmd_daily)

    s = sub.add_parser("contact-add", help="add a referral contact (college alum, ex-colleague, recruiter)")
    s.add_argument("--name", required=True)
    s.add_argument("--company", help="their current company (defaults to the job's company with --job)")
    s.add_argument("--title")
    s.add_argument("--linkedin", help="https://www.linkedin.com/in/<handle>/")
    s.add_argument("--email")
    s.add_argument("--relation", choices=referrals.RELATIONS, default="other")
    s.add_argument("--detail", help="e.g. 'AIT 2019 batch' or 'Druva 2020-23'")
    s.add_argument("--note")
    s.add_argument("--job", type=int, help="also open a referral thread for this job, with drafted messages")
    s.set_defaults(fn=cmd_contact_add)

    s = sub.add_parser("contact-add-json", help="add many contacts: [{name, company, title, linkedin_url, relation, relation_detail, job_id}]")
    s.add_argument("file")
    s.set_defaults(fn=cmd_contact_add_json)

    s = sub.add_parser("contacts", help="list referral contacts")
    s.add_argument("--company")
    s.set_defaults(fn=cmd_contact_list)

    s = sub.add_parser("referrals", help="list referral threads")
    s.add_argument("--job", type=int)
    s.add_argument("--due", action="store_true", help="only threads whose follow-up is due")
    s.add_argument("--open", action="store_true", help="hide closed threads")
    s.set_defaults(fn=cmd_referral_list)

    s = sub.add_parser("referral", help="show one referral thread and its drafted messages")
    s.add_argument("id", type=int)
    s.set_defaults(fn=cmd_referral_show)

    s = sub.add_parser("referral-draft", help="redraft a thread's messages (templates, or --llm for Claude)")
    s.add_argument("id", type=int)
    s.add_argument("--llm", action="store_true")
    s.set_defaults(fn=cmd_referral_draft)

    s = sub.add_parser("referral-status", help="record what happened on a referral thread")
    s.add_argument("id", type=int)
    s.add_argument("status", choices=(*referrals.STATUSES, "nudged"))
    s.add_argument("--note")
    s.add_argument("--follow-up", help="YYYY-MM-DD; overrides the automatic date")
    s.set_defaults(fn=cmd_referral_status)

    s = sub.add_parser("followups", help="applications and referral threads that need a follow-up today")
    s.set_defaults(fn=cmd_followups)

    s = sub.add_parser("followed-up", help="log that you followed up on an application; schedules the next one")
    s.add_argument("id", type=int)
    s.add_argument("--note")
    s.set_defaults(fn=cmd_followed_up)

    s = sub.add_parser("ingest", help="load jobs from a portal extractor's KBJSON output (file, or - for stdin)")
    s.add_argument("file")
    s.add_argument("--source", default="portal")
    s.set_defaults(fn=cmd_ingest)

    s = sub.add_parser("need-jd", help="qualified jobs with no full description yet (open each, then set-jd)")
    s.add_argument("--source")
    s.set_defaults(fn=cmd_need_jd)

    s = sub.add_parser("sync", help="sync private data with your other computers (./kb also does this around every command)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--setup", action="store_true", help="connect this computer and download the data")
    g.add_argument("--first-upload", action="store_true", help="connect the computer that has the real data and upload it")
    g.add_argument("--keep", choices=("mine", "theirs"), help="after separate changes on two computers: which copy to keep")
    s.set_defaults(fn=cmd_sync)

    a = p.parse_args(argv)
    if a.fn is cmd_sync or not sync.automatic():
        return a.fn(a)
    try:
        sync.before()
    except sync.SyncError as e:
        raise SystemExit(f"Sync: {e}")
    try:
        a.fn(a)
    finally:
        sync.after()


if __name__ == "__main__":
    main()
