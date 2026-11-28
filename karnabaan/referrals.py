"""Referral outreach: contacts (college alumni, ex-colleagues) and one outreach thread per job.

Nothing here sends a message. Drafts are written from config/referrals.yml templates and
config/profile.yml facts; you (or the agent, after your yes) send them on LinkedIn.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import sqlite3
from typing import Any

from . import config, db

RELATIONS = ("college", "druva", "other")
# connect_sent: connection request out   connected: accepted, ask not sent yet
# asked: referral ask sent               replied: they answered, no referral yet
# referred: referral submitted            declined / no_response: closed
STATUSES = ("to_contact", "connect_sent", "connected", "asked", "replied", "referred", "declined", "no_response")
OPEN = ("to_contact", "connect_sent", "connected", "asked", "replied")
# Statuses that start a wait for their reply.
WAITING = ("connect_sent", "asked")

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  company TEXT,
  company_key TEXT,
  title TEXT,
  linkedin_url TEXT UNIQUE,
  email TEXT,
  relation TEXT NOT NULL DEFAULT 'other',
  relation_detail TEXT,
  notes TEXT,
  added_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS contacts_company ON contacts(company_key);
CREATE TABLE IF NOT EXISTS outreach(
  id INTEGER PRIMARY KEY,
  job_id INTEGER NOT NULL,
  contact_id INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'to_contact',
  connect_message TEXT,
  ask_message TEXT,
  follow_up_message TEXT,
  sent_at TEXT,
  replied_at TEXT,
  next_follow_up TEXT,
  follow_ups INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  updated_at TEXT NOT NULL,
  UNIQUE(job_id, contact_id)
);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def settings() -> dict[str, Any]:
    return config.load("referrals.yml") or {}


def linkedin_key(url: str | None) -> str | None:
    """linkedin.com/in/<handle> in one canonical form, so a person is stored once."""
    if not url:
        return None
    m = re.search(r"linkedin\.com/in/([^/?#]+)", url)
    return f"https://www.linkedin.com/in/{m.group(1).lower()}/" if m else url.strip()


# ---------------------------------------------------------------- contacts

def add_contact(conn: sqlite3.Connection, c: dict[str, Any]) -> tuple[int, bool]:
    ensure(conn)
    if not c.get("name"):
        raise ValueError("contact needs a name")
    relation = c.get("relation") or "other"
    if relation not in RELATIONS:
        raise ValueError(f"relation must be one of {', '.join(RELATIONS)}")
    url = linkedin_key(c.get("linkedin_url"))
    if url:
        row = conn.execute("SELECT id FROM contacts WHERE linkedin_url=?", (url,)).fetchone()
        if row:
            # Fill blanks only; never overwrite what you typed.
            for key in ("company", "title", "email", "relation_detail"):
                if c.get(key):
                    conn.execute(f"UPDATE contacts SET {key}=COALESCE(NULLIF({key},''),?) WHERE id=?", (c[key], row["id"]))
            if c.get("company"):
                conn.execute("UPDATE contacts SET company_key=? WHERE id=?", (db.company_key(c["company"]), row["id"]))
            return row["id"], False
    cur = conn.execute(
        """INSERT INTO contacts(name, company, company_key, title, linkedin_url, email, relation,
                                relation_detail, notes, added_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (c["name"].strip(), c.get("company"), db.company_key(c.get("company")), c.get("title"), url,
         c.get("email"), relation, c.get("relation_detail"), c.get("notes"), db.now()))
    return cur.lastrowid, True


def contacts_at(conn: sqlite3.Connection, company: str) -> list[sqlite3.Row]:
    ensure(conn)
    return conn.execute("SELECT * FROM contacts WHERE company_key=? ORDER BY relation, name",
                        (db.company_key(company),)).fetchall()


# ---------------------------------------------------------------- drafting

def _facts(profile: dict[str, Any]) -> dict[str, str]:
    cand, cur = profile.get("candidate", {}), profile.get("current", {})
    edu = (profile.get("education") or [{}])[0]
    exp = (profile.get("experience") or [{}])[0]
    nets = settings().get("networks", {})
    pitch = settings().get("pitch") or ""
    if not pitch and exp.get("highlights"):
        pitch = exp["highlights"][0].split(";")[0].strip().rstrip(".") + "."
    years = cur.get("total_experience_years")
    return {
        "my_name": cand.get("full_name", ""), "my_first": cand.get("first_name", ""),
        "school": nets.get("college", {}).get("school") or edu.get("institute", ""),
        "school_short": nets.get("college", {}).get("school_short") or edu.get("institute", ""),
        "grad_year": str(edu.get("end", ""))[:4], "employer": cur.get("company", ""),
        "employer_since": str(cur.get("employment_start") or cur.get("since") or "")[:4],
        "years": str(math.floor(float(years))) if isinstance(years, (int, float)) else "5",
        "highlight": pitch,
    }


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def draft(profile: dict[str, Any], contact: Any, job: Any) -> dict[str, str]:
    """Fill the templates for this contact and job. Unknown placeholders stay visible."""
    tpl = settings().get("templates", {})
    t = tpl.get(contact["relation"]) or tpl.get("other", {})
    first = (contact["name"] or "").split()[0] if contact["name"] else "there"
    v = _Blank(_facts(profile), first=first, company=job["company"] or "", title=job["title"] or "",
               job_url=job["url"] or "", resume_url=(job["resume_url"] or "(resume link)"))
    out = {k: re.sub(r"[ \t]+", " ", (t.get(k) or "").format_map(v)).strip() for k in ("connect", "ask", "follow_up")}
    if len(out["connect"]) > 300:
        out["connect"] = out["connect"][:297].rsplit(" ", 1)[0] + "…"
    return out


# ---------------------------------------------------------------- outreach

def link(conn: sqlite3.Connection, job_id: int, contact_id: int, profile: dict[str, Any] | None = None) -> tuple[int, bool]:
    ensure(conn)
    row = conn.execute("SELECT id FROM outreach WHERE job_id=? AND contact_id=?", (job_id, contact_id)).fetchone()
    if row:
        return row["id"], False
    job = db.get_job(conn, job_id)
    contact = conn.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
    msgs = draft(profile or config.profile(), contact, job)
    cur = conn.execute(
        """INSERT INTO outreach(job_id, contact_id, connect_message, ask_message, follow_up_message,
                                next_follow_up, updated_at) VALUES(?,?,?,?,?,?,?)""",
        (job_id, contact_id, msgs["connect"], msgs["ask"], msgs["follow_up"], db.today(), db.now()))
    db.log(conn, job_id, "referral:added", contact["name"])
    return cur.lastrowid, True


def redraft(conn: sqlite3.Connection, outreach_id: int, msgs: dict[str, str] | None = None) -> None:
    o = get(conn, outreach_id)
    if msgs is None:
        job = db.get_job(conn, o["job_id"])
        contact = conn.execute("SELECT * FROM contacts WHERE id=?", (o["contact_id"],)).fetchone()
        msgs = draft(config.profile(), contact, job)
    conn.execute("UPDATE outreach SET connect_message=?, ask_message=?, follow_up_message=?, updated_at=? WHERE id=?",
                 (msgs.get("connect"), msgs.get("ask"), msgs.get("follow_up"), db.now(), outreach_id))


def get(conn: sqlite3.Connection, outreach_id: int) -> sqlite3.Row:
    ensure(conn)
    row = conn.execute("SELECT * FROM outreach WHERE id=?", (outreach_id,)).fetchone()
    if not row:
        raise SystemExit(f"No outreach with id {outreach_id}")
    return row


def _plus(days: int) -> str:
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


def update(conn: sqlite3.Connection, outreach_id: int, status: str | None = None, *, notes: str | None = None,
           next_follow_up: str | None = None, followed_up: bool = False, **messages: str) -> sqlite3.Row:
    o = get(conn, outreach_id)
    s = settings()
    fields: dict[str, Any] = {}
    if status and status != o["status"]:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        fields["status"] = status
        if status in WAITING:
            fields["sent_at"] = db.now()
            fields["follow_ups"] = 0
            fields["next_follow_up"] = _plus(s.get("follow_up_days", 5))
        elif status == "connected":
            fields["next_follow_up"] = db.today()    # send the ask now
        elif status in ("replied", "referred", "declined", "no_response"):
            fields["next_follow_up"] = None
            if status in ("replied", "referred"):
                fields["replied_at"] = db.now()
    if followed_up:
        fields["follow_ups"] = o["follow_ups"] + 1
        # One nudge, then give up quietly.
        fields["next_follow_up"] = _plus(s.get("give_up_days", 12) - s.get("follow_up_days", 5)) \
            if o["follow_ups"] == 0 else None
        if o["follow_ups"] >= 1:
            fields["status"] = "no_response"
    if next_follow_up is not None:
        fields["next_follow_up"] = next_follow_up or None
    if notes is not None:
        fields["notes"] = notes or None
    for key in ("connect_message", "ask_message", "follow_up_message"):
        if key in messages and messages[key] is not None:
            fields[key] = messages[key]
    if fields:
        sets = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE outreach SET {sets}, updated_at=? WHERE id=?", (*fields.values(), db.now(), outreach_id))
        contact = conn.execute("SELECT name FROM contacts WHERE id=?", (o["contact_id"],)).fetchone()
        if "status" in fields:
            db.log(conn, o["job_id"], f"referral:{fields['status']}", contact["name"])
        elif followed_up:
            db.log(conn, o["job_id"], "referral:nudged", contact["name"])
    return get(conn, outreach_id)


def rows(conn: sqlite3.Connection, job_id: int | None = None, due_only: bool = False) -> list[dict[str, Any]]:
    ensure(conn)
    sql = """SELECT o.*, c.name, c.title AS contact_title, c.company AS contact_company, c.linkedin_url,
                    c.email, c.relation, c.relation_detail, j.company, j.title AS job_title, j.url AS job_url,
                    j.status AS job_status, j.score
             FROM outreach o JOIN contacts c ON c.id=o.contact_id JOIN jobs j ON j.id=o.job_id"""
    where, args = [], []
    if job_id is not None:
        where.append("o.job_id=?"); args.append(job_id)
    if due_only:
        where.append("o.next_follow_up IS NOT NULL AND o.next_follow_up<=?"); args.append(db.today())
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(o.next_follow_up,'9999'), o.updated_at DESC"
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def next_action(o: dict[str, Any]) -> str:
    return {
        "to_contact": "send connection request",
        "connect_sent": "waiting to accept · nudge if no reply",
        "connected": "send the referral ask",
        "asked": "waiting for reply · one nudge allowed",
        "replied": "reply / share resume",
    }.get(o["status"], "")


# ---------------------------------------------------------------- applications

def mark_application_followed_up(conn: sqlite3.Connection, job_id: int, note: str | None = None) -> str:
    """You followed up on an application (email, recruiter ping, portal message)."""
    days = settings().get("application_follow_up_days", 7)
    nxt = _plus(days)
    conn.execute("UPDATE jobs SET follow_up_date=?, updated_at=? WHERE id=?", (nxt, db.now(), job_id))
    db.log(conn, job_id, "followed_up", note or f"next follow-up {nxt}")
    return nxt
