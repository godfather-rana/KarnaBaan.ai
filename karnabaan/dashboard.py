"""Local applications dashboard: ./kb dashboard  ->  http://127.0.0.1:8765

A JSON API over the tracker database plus a single-page UI (karnabaan/web/index.html).
Bound to 127.0.0.1 only: it serves your private tracker, resumes and answers.
"""
from __future__ import annotations

import json
import mimetypes
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import config, db, referrals, sync

WEB = Path(__file__).with_name("web")
PIPELINE = ("shortlisted", "prepared", "awaiting_approval", "approved", "submitted",
            "interviewing", "offer", "rejected", "skipped")
# Statuses you may set from the dashboard. Pipeline-owned ones stay with the CLI and agent.
USER_STATUSES = ("submitted", "interviewing", "offer", "rejected", "skipped")


def _json(v: str | None, default: Any) -> Any:
    try:
        return json.loads(v) if v else default
    except json.JSONDecodeError:
        return default


def _files(r: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if r["resume_path"]:
        out["resume"] = f"/file/{r['id']}/resume"
        out["tex"] = f"/file/{r['id']}/tex"
    if r["cover_letter_path"]:
        folder = (config.ROOT / r["cover_letter_path"]).parent
        if any(folder.glob("*_Cover_Letter.pdf")):
            out["cover_pdf"] = f"/file/{r['id']}/coverpdf"
        out["cover_md"] = f"/file/{r['id']}/cover"
    if r["answers_path"]:
        out["answers"] = f"/file/{r['id']}/answers"
    if r["resume_url"]:
        out["github"] = r["resume_url"]
    return out


def _summary(r: Any) -> dict[str, Any]:
    s = _json(r["score_json"], {})
    return {
        "id": r["id"], "company": r["company"], "title": r["title"], "location": r["location"],
        "url": r["url"], "source": r["source"], "score": r["score"], "status": r["status"],
        "status_reason": r["status_reason"], "experience": r["experience_text"] or s.get("experience_required"),
        "posted_at": r["posted_at"], "first_seen": r["first_seen"], "submitted_at": r["submitted_at"],
        "follow_up_date": r["follow_up_date"], "recruiter": r["recruiter"], "notes": r["notes"],
        "missing_skills": _json(r["missing_skills"], []), "matched_skills": s.get("matched_skills", []),
        "focus": s.get("focus"), "files": _files(r), "updated_at": r["updated_at"],
    }


def _outreach(o: dict[str, Any]) -> dict[str, Any]:
    keep = ("id", "job_id", "contact_id", "status", "name", "contact_title", "contact_company", "linkedin_url",
            "email", "relation", "relation_detail", "company", "job_title", "job_url", "job_status", "score",
            "connect_message", "ask_message", "follow_up_message", "sent_at", "replied_at", "next_follow_up",
            "follow_ups", "notes", "updated_at")
    out = {k: o.get(k) for k in keep}
    out["next_action"] = referrals.next_action(o)
    return out


def api_jobs(scope: str) -> dict[str, Any]:
    with db.connect() as conn:
        if scope == "all":
            rows = conn.execute("SELECT * FROM jobs WHERE status NOT IN ('discovered') "
                                "ORDER BY COALESCE(score,-1) DESC, id DESC LIMIT 600").fetchall()
        else:
            rows = conn.execute(f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(PIPELINE))}) "
                                "ORDER BY COALESCE(score,0) DESC", PIPELINE).fetchall()
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
        today = db.today()
        relevant_today = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE first_seen=? AND status NOT IN ('filtered_out','duplicate')",
            (today,)).fetchone()[0]
        submitted_by_day = conn.execute(
            "SELECT substr(submitted_at,1,10) d, COUNT(*) FROM jobs WHERE submitted_at IS NOT NULL "
            "GROUP BY d ORDER BY d DESC LIMIT 14").fetchall()
        sources = conn.execute(
            "SELECT COALESCE(source,'other'), COUNT(*) FROM jobs WHERE score IS NOT NULL GROUP BY 1").fetchall()
        outreach = referrals.rows(conn)
    by_job: dict[int, dict[str, int]] = {}
    for o in outreach:
        d = by_job.setdefault(o["job_id"], {"total": 0, "open": 0, "referred": 0})
        d["total"] += 1
        d["open"] += o["status"] in referrals.OPEN
        d["referred"] += o["status"] == "referred"
    jobs = [_summary(r) for r in rows]
    for j in jobs:
        j["referrals"] = by_job.get(j["id"])
    return {
        "outreach": [_outreach(o) for o in outreach], "referral_statuses": list(referrals.STATUSES),
        "today": today, "jobs": jobs, "counts": counts,
        "relevant_today": relevant_today, "statuses": list(db.STATUSES), "user_statuses": list(USER_STATUSES),
        "cutoff": config.search().get("min_match_score", 75),
        "submitted_by_day": [{"day": d, "n": n} for d, n in submitted_by_day],
        "sources": [{"source": s, "n": n} for s, n in sources],
    }


def api_job(job_id: int) -> dict[str, Any] | None:
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not r:
            return None
        events = conn.execute("SELECT at, action, detail FROM events WHERE job_id=? ORDER BY id", (job_id,)).fetchall()
        threads = [_outreach(o) for o in referrals.rows(conn, job_id)]
        linked = {o["contact_id"] for o in threads}
        known = [dict(c) for c in referrals.contacts_at(conn, r["company"] or "") if c["id"] not in linked]
    out = _summary(r)
    out["referral_threads"] = threads
    out["known_contacts"] = [{k: c[k] for k in ("id", "name", "title", "relation", "relation_detail", "linkedin_url")} for c in known]
    nets = referrals.settings().get("networks", {})
    out["search_links"] = _search_links(r["company"] or "", nets)
    score = _json(r["score_json"], {})
    out.update({
        "breakdown": score.get("breakdown", {}), "rationale": score.get("rationale"),
        "red_flags": score.get("red_flags", []), "company_type": score.get("company_type"),
        "description": r["description"] or "",
        "events": [{"at": e["at"], "action": e["action"], "detail": _json(e["detail"], e["detail"])} for e in events],
        "repo_folder": r["repo_folder"],
    })
    if r["answers_path"] and (config.ROOT / r["answers_path"]).exists():
        pack = _json((config.ROOT / r["answers_path"]).read_text(encoding="utf-8"), {})
        out["needs_user_input"] = pack.get("needs_user_input", [])
        out["gaps_to_address"] = pack.get("gaps_to_address_honestly", [])
    return out


def _search_links(company: str, nets: dict[str, Any]) -> list[dict[str, str]]:
    """Where to look for people. You open these yourself in LinkedIn."""
    from urllib.parse import quote
    links = []
    school = nets.get("college", {}).get("linkedin_school")
    if school:
        links.append({"label": f"{nets['college'].get('label', 'Alumni')} at {company}",
                      "url": f"https://www.linkedin.com/school/{school}/people/?keywords={quote(company)}"})
    druva = nets.get("druva", {}).get("company")
    if druva:
        links.append({"label": f"Ex-{druva} at {company}",
                      "url": "https://www.linkedin.com/search/results/people/?keywords="
                             + quote(f"{company} {druva}")})
    links.append({"label": f"Recruiters at {company}",
                  "url": "https://www.linkedin.com/search/results/people/?keywords="
                         + quote(f"{company} technical recruiter India")})
    return links


def add_referral(job_id: int, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not r:
            return 404, {"error": "not found"}
        try:
            if body.get("contact_id"):
                cid = int(body["contact_id"])
            else:
                cid, _ = referrals.add_contact(conn, {
                    "name": (body.get("name") or "").strip(), "company": body.get("company") or r["company"],
                    "title": body.get("title"), "linkedin_url": body.get("linkedin_url"),
                    "relation": body.get("relation") or "other", "relation_detail": body.get("relation_detail")})
            referrals.link(conn, job_id, cid)
        except ValueError as e:
            return 400, {"error": str(e)}
    return 200, api_job(job_id) or {}


def update_outreach(oid: int, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    with db.connect() as conn:
        referrals.ensure(conn)
        o = conn.execute("SELECT job_id FROM outreach WHERE id=?", (oid,)).fetchone()
        if not o:
            return 404, {"error": "not found"}
        try:
            if body.get("redraft"):
                referrals.redraft(conn, oid)
            referrals.update(conn, oid, body.get("status"), notes=body.get("notes"),
                             next_follow_up=body.get("next_follow_up"), followed_up=bool(body.get("nudged")),
                             connect_message=body.get("connect_message"), ask_message=body.get("ask_message"),
                             follow_up_message=body.get("follow_up_message"))
        except ValueError as e:
            return 400, {"error": str(e)}
        job_id = o["job_id"]
    return 200, api_job(job_id) or {}


def update_job(job_id: int, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not r:
            return 404, {"error": "not found"}
        if body.get("action") == "followed_up":  # logs it, schedules the next one
            referrals.mark_application_followed_up(conn, job_id, body.get("note"))
            body = {}
        status = body.get("status") or r["status"]
        if status != r["status"] and status not in USER_STATUSES:
            return 400, {"error": f"'{status}' is set by the pipeline, not the dashboard"}
        fields: dict[str, Any] = {}
        for key in ("follow_up_date", "recruiter", "notes"):
            if key in body:
                fields[key] = body[key] or None
        if status == "submitted" and r["status"] != "submitted":
            fields["submitted_at"] = db.now()
            if not fields.get("follow_up_date") and not r["follow_up_date"]:
                days = referrals.settings().get("application_follow_up_days", 7)
                fields["follow_up_date"] = (db.dt.date.today() + db.dt.timedelta(days=days)).isoformat()
        if status != r["status"]:
            db.set_status(conn, job_id, status, "updated from dashboard", **fields)
        elif fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE jobs SET {sets}, updated_at=? WHERE id=?", (*fields.values(), db.now(), job_id))
            db.log(conn, job_id, "edited", list(fields))
    return 200, api_job(job_id) or {}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str = "application/json", extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, data: Any) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode())

    def log_message(self, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        u = urlparse(self.path)
        parts = u.path.strip("/").split("/")
        if u.path in ("/", "/index.html"):
            return self._send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/jobs":
            if sync.automatic():  # show what your other computer changed
                try:
                    sync.before()
                except sync.SyncError as e:
                    print(f"Sync: {e}", file=sys.stderr)
            scope = parse_qs(u.query).get("scope", ["pipeline"])[0]
            return self._send_json(200, api_jobs(scope))
        if len(parts) == 3 and parts[:2] == ["api", "job"] and parts[2].isdigit():
            job = api_job(int(parts[2]))
            return self._send_json(200 if job else 404, job or {"error": "not found"})
        if len(parts) == 3 and parts[0] == "file" and parts[1].isdigit():
            return self._file(int(parts[1]), parts[2])
        self._send(404, b"Not found", "text/plain")

    def _file(self, job_id: int, kind: str) -> None:
        with db.connect() as conn:
            r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not r:
            return self._send(404, b"Not found", "text/plain")
        cover_pdf = None
        if r["cover_letter_path"]:
            cover_pdf = next((config.ROOT / r["cover_letter_path"]).parent.glob("*_Cover_Letter.pdf"), None)
        rel = {"resume": r["resume_path"],
               "tex": r["resume_path"] and str(Path(r["resume_path"]).with_suffix(".tex")),
               "coverpdf": cover_pdf and str(cover_pdf.relative_to(config.ROOT)),
               "cover": r["cover_letter_path"], "answers": r["answers_path"]}.get(kind)
        if not rel:
            return self._send(404, b"Not found", "text/plain")
        f = (config.ROOT / rel).resolve()
        if not f.is_file() or config.APPLICATIONS.resolve() not in f.parents:
            return self._send(404, b"Not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "text/plain"
        if f.suffix in (".md", ".tex", ".json"):
            ctype = "text/plain; charset=utf-8"
        inline = kind in ("answers", "cover") or "view" in parse_qs(urlparse(self.path).query)
        disp = "inline" if inline else f'attachment; filename="{f.name}"'
        self._send(200, f.read_bytes(), ctype, {"Content-Disposition": disp})

    def do_POST(self) -> None:
        parts = urlparse(self.path).path.strip("/").split("/")
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send_json(400, {"error": "bad json"})
        if not sync.automatic():
            return self._post(parts, body)
        try:
            sync.before()
        except sync.SyncError as e:
            return self._send_json(409, {"error": f"Sync: {e}"})
        self._post(parts, body)
        threading.Thread(target=sync.after).start()

    def _post(self, parts: list[str], body: dict[str, Any]) -> None:
        if len(parts) == 3 and parts[:2] == ["api", "job"] and parts[2].isdigit():
            return self._send_json(*update_job(int(parts[2]), body))
        if len(parts) == 4 and parts[:2] == ["api", "job"] and parts[2].isdigit() and parts[3] == "referrals":
            return self._send_json(*add_referral(int(parts[2]), body))
        if len(parts) == 3 and parts[:2] == ["api", "outreach"] and parts[2].isdigit():
            return self._send_json(*update_outreach(int(parts[2]), body))
        self._send(404, b"Not found", "text/plain")


def serve(port: int = 8765) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"KarnaBaan dashboard on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    server.serve_forever()
