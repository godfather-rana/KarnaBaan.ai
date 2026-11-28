"""SQLite store: one row per job posting, plus an audit log."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import config

# Status lifecycle. The pipeline moves a job left to right; you own the last four.
STATUSES = [
    "discovered",      # found, not yet filtered
    "qualified",       # passed hard filters, waiting for a score
    "filtered_out",    # failed a hard rule (title, location, experience, company type)
    "duplicate",       # same posting seen under another URL
    "already_applied", # matched your application history
    "scored_low",      # Claude score below the cutoff
    "shortlisted",     # score at or above the cutoff
    "prepared",        # cover letter and answers written
    "awaiting_approval",  # form filled, stopped before Submit
    "approved",        # you approved the submit
    "submitted",       # confirmation page seen
    "skipped",         # you chose not to apply
    "interviewing",
    "rejected",
    "offer",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  fingerprint TEXT NOT NULL,
  source TEXT,
  company TEXT,
  title TEXT,
  location TEXT,
  description TEXT,
  posted_at TEXT,
  first_seen TEXT NOT NULL,
  experience_text TEXT,
  exp_min REAL,
  exp_max REAL,
  status TEXT NOT NULL DEFAULT 'discovered',
  status_reason TEXT,
  score INTEGER,
  score_json TEXT,
  missing_skills TEXT,
  company_type TEXT,
  resume_version TEXT,
  cover_letter_path TEXT,
  answers_path TEXT,
  recruiter TEXT,
  follow_up_date TEXT,
  approved_at TEXT,
  submitted_at TEXT,
  updated_at TEXT,
  notes TEXT
);
CREATE INDEX IF NOT EXISTS jobs_fp ON jobs(fingerprint);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS applied_history(
  id INTEGER PRIMARY KEY,
  company TEXT NOT NULL,
  title TEXT,
  url TEXT,
  applied_on TEXT,
  source TEXT
);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  job_id INTEGER,
  at TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT
);
"""

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                   "ref", "refid", "trk", "trackingid", "src", "source", "lever-source", "gh_src"}


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def today() -> str:
    return dt.date.today().isoformat()


def canonical_url(url: str) -> str:
    """Strip tracking parameters and fragments so one posting has one URL."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in TRACKING_PARAMS]
    path = parts.path.rstrip("/") or "/"
    # LinkedIn: /jobs/view/<slug>-<id> and /jobs/view/<id> are the same posting.
    m = re.search(r"linkedin\.com/jobs/view/(?:.*-)?(\d+)", url)
    if m:
        return f"https://www.linkedin.com/jobs/view/{m.group(1)}"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(query), ""))


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def company_key(company: str | None) -> str:
    """'Razorpay Software Private Limited' and 'razorpay' compare equal."""
    words = norm(company).split()
    drop = {"inc", "ltd", "llc", "limited", "private", "pvt", "technologies", "technology",
            "software", "labs", "india", "corp", "corporation", "co", "the", "job", "board", "jobs", "careers"}
    kept = [w for w in words if w not in drop]
    return "".join(kept or words)


def fingerprint(company: str, title: str, location: str = "") -> str:
    """Same company + same title = same job, whatever the portal or city spelling."""
    key = f"{company_key(company)}|{norm(title)}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    for col in ("resume_path", "resume_url", "repo_folder", "apply_url"):
        if col not in have:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def log(conn: sqlite3.Connection, job_id: int | None, action: str, detail: Any = None) -> None:
    conn.execute(
        "INSERT INTO events(job_id, at, action, detail) VALUES(?,?,?,?)",
        (job_id, now(), action, json.dumps(detail, ensure_ascii=False) if detail is not None else None),
    )


def upsert_job(conn: sqlite3.Connection, job: dict[str, Any]) -> tuple[int, bool]:
    """Insert a job if its URL is new. Returns (id, inserted).

    A job seen again keeps its status; an empty description is filled in if the
    new copy has one.
    """
    url = canonical_url(job["url"])
    row = conn.execute("SELECT id, description FROM jobs WHERE url=?", (url,)).fetchone()
    if row:
        if job.get("description") and not row["description"]:
            conn.execute("UPDATE jobs SET description=?, updated_at=? WHERE id=?",
                         (job["description"], now(), row["id"]))
        return row["id"], False
    cur = conn.execute(
        """INSERT INTO jobs(url, fingerprint, source, company, title, location, description,
                            posted_at, first_seen, recruiter, updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (url, fingerprint(job.get("company", ""), job.get("title", ""), job.get("location", "")),
         job.get("source"), job.get("company"), job.get("title"), job.get("location"),
         job.get("description"), job.get("posted_at"), today(), job.get("recruiter"), now()),
    )
    log(conn, cur.lastrowid, "discovered", {"source": job.get("source")})
    return cur.lastrowid, True


def set_status(conn: sqlite3.Connection, job_id: int, status: str, reason: str | None = None,
               **fields: Any) -> None:
    if status not in STATUSES:
        raise ValueError(f"Unknown status {status!r}. Use one of: {', '.join(STATUSES)}")
    cols = ["status=?", "status_reason=?", "updated_at=?"]
    vals: list[Any] = [status, reason, now()]
    for key, value in fields.items():
        cols.append(f"{key}=?")
        vals.append(value)
    vals.append(job_id)
    conn.execute(f"UPDATE jobs SET {', '.join(cols)} WHERE id=?", vals)
    log(conn, job_id, f"status:{status}", reason)


def get_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise SystemExit(f"No job with id {job_id}")
    return row
