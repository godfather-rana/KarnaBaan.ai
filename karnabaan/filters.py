"""Hard rules applied before any Claude call. Cheap, deterministic, explainable."""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
from typing import Any

from . import db

WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15}

_NUM = r"(\d{1,2}(?:\.\d)?|" + "|".join(WORD_NUMS) + r")"
EXP_PATTERNS = [
    # 5-8 years, 5 to 8 yrs, 5 – 8+ years
    re.compile(_NUM + r"\s*\+?\s*(?:-|–|to)\s*" + _NUM + r"\s*\+?\s*(?:years|yrs|year)", re.I),
    # 5+ years, minimum 5 years, at least five years
    re.compile(r"(?:minimum|min\.?|at least|over)?\s*(?:of\s*)?" + _NUM + r"\s*\+?\s*(?:years|yrs|year)", re.I),
]
EXP_CONTEXT = re.compile(r"experience|exp\b|industry|professional|software|engineering|develop", re.I)


def _num(s: str) -> float:
    return float(WORD_NUMS.get(s.lower(), s))


def experience_range(text: str | None) -> tuple[float | None, float | None, str | None]:
    """The experience requirement stated in a JD: (min, max, matched text).

    Only lines mentioning experience count, so '10 years of company history' is
    ignored. JDs often say '5+ years overall, 3+ years of Go'; the largest
    minimum is the binding one, so that is what is returned.
    """
    if not text:
        return None, None, None
    best: tuple[float, float | None, str] | None = None
    for line in re.split(r"[\n;•]|\.\s", text):
        if not EXP_CONTEXT.search(line):
            continue
        for pat in EXP_PATTERNS:  # range pattern first; a range line skips the single pattern
            found = False
            for m in pat.finditer(line):
                groups = [g for g in m.groups() if g]
                lo = _num(groups[0])
                hi = _num(groups[1]) if len(groups) > 1 else None
                if lo > 25 or (hi is not None and hi < lo):
                    continue
                found = True
                if best is None or lo > best[0]:
                    best = (lo, hi, m.group(0).strip())
            if found:
                break
    return best if best else (None, None, None)


def _words(text: str) -> str:
    return " " + db.norm(text) + " "


def has_word(text: str, phrase: str) -> bool:
    return f" {db.norm(phrase)} " in _words(text)


def title_ok(title: str, search: dict[str, Any]) -> tuple[bool, str]:
    t = title or ""
    for bad in search.get("exclude_title_words", []):
        if has_word(t, bad):
            return False, f"title contains '{bad}'"
    # Level I titles are entry level: "Software Engineer I", "SDE 1", "SDE-I".
    if re.search(r"\b(engineer|developer|sde)\s*[-–]?\s*(i|1)\b(?![\w/])", t, re.I) \
            and not re.search(r"\b(senior|sr)\b", t, re.I):
        return False, "entry-level title (level I)"
    targets = search.get("target_titles", [])
    if any(has_word(t, x) for x in targets):
        return True, "title matches a target"
    # Generic engineering titles still pass: scoring decides.
    if re.search(r"\b(software|backend|back-end|platform|infrastructure|distributed|systems|golang|go|ai|llm|genai|gen ai|ml platform)\b.*\b(engineer|developer|sde)\b", t, re.I) \
            or re.search(r"\bsde\b|\bsmts\b|\bmts\b|member of technical staff", t, re.I):
        return True, "generic engineering title"
    return False, "title is not an engineering role in scope"


def location_ok(location: str, description: str | None, search: dict[str, Any]) -> tuple[bool, str]:
    loc = (location or "").lower()
    cfg = search.get("locations", {})
    cities = [c.lower() for c in cfg.get("cities", [])]
    if any(c in loc for c in cities):
        return True, "preferred city"
    is_remote = any(m in loc for m in cfg.get("remote_markers", ["remote"]))
    if not is_remote:
        if not loc.strip():
            return True, "location not stated; scoring will check"
        return False, f"location '{location}' is not Pune, Bengaluru, Hyderabad or remote"
    if any(re.search(rf"\b{re.escape(m)}\b", loc) for m in cfg.get("remote_india_markers", [])):
        return True, "remote, open to India"
    # "Remote - US", "Remote, Poland", "US - Seattle (Remote)": any place named
    # that is not India means the role is region-locked elsewhere.
    leftover = re.sub(r"\b(remote|hybrid|onsite|on-site|fully|first|work from home|wfh|only|or)\b", " ", loc)
    if re.search(r"[a-z]{2,}", leftover):
        return False, f"remote but limited to '{location.strip()}'"
    jd = (description or "").lower()
    if re.search(r"\b(us|u\.s\.|united states|canada|europe|emea|uk|latam) (only|based|residents?)\b", jd):
        return False, "remote, JD limits it to another region"
    if re.search(r"\b(india|apac)\b", jd):
        return True, "remote; JD mentions India/APAC"
    return True, "remote, region not stated; scoring will check"


def experience_ok(exp_min: float | None, exp_max: float | None, search: dict[str, Any]) -> tuple[bool, str]:
    cfg = search.get("experience", {})
    if exp_min is None:
        return True, "experience not stated"
    if exp_min > cfg.get("max_required_min_years", 7):
        return False, f"needs {exp_min:g}+ years"
    if exp_max is not None and exp_max < cfg.get("min_required_max_years", 4):
        return False, f"capped at {exp_max:g} years (too junior)"
    return True, "experience in range"


def company_ok(company: str, companies: dict[str, Any]) -> tuple[bool, str]:
    for skip in companies.get("skip_companies", []):
        if has_word(company, skip):
            return False, f"skipped company '{skip}'"
    for svc in companies.get("services_companies", []):
        if has_word(company, svc):
            return False, f"services/consulting company ('{svc}')"
    return True, "not a known services firm"


def salary_ok(notes: str | None, search: dict[str, Any]) -> tuple[bool, str]:
    """Portals like Wellfound list a pay band ("₹12L – ₹25L"). A top end below the floor is out."""
    floor = search.get("min_listed_salary_lpa")
    m = re.search(r"compensation:\s*₹?\s*([\d.]+)\s*L\s*[–-]\s*₹?\s*([\d.]+)\s*(L|cr)", notes or "", re.I)
    if not floor or not m:
        return True, "no listed pay band"
    top = float(m.group(2)) * (100 if m.group(3).lower() == "cr" else 1)
    if top < floor:
        return False, f"listed pay tops out at {top:g} LPA (floor {floor})"
    return True, f"listed pay up to {top:g} LPA"


def age_ok(posted_at: str | None, search: dict[str, Any]) -> tuple[bool, str]:
    if not posted_at:
        return True, "posting date unknown"
    try:
        posted = dt.date.fromisoformat(posted_at[:10])
    except ValueError:
        return True, "posting date unparsed"
    age = (dt.date.today() - posted).days
    limit = search.get("max_posting_age_days", 21)
    if age > limit:
        return False, f"posted {age} days ago"
    return True, f"posted {age} days ago"


ABBREV = {"swe": "software engineer", "sde": "software development engineer", "sr": "senior",
          "eng": "engineer", "dev": "developer", "mts": "member technical staff", "ii": "2", "iii": "3"}
STOP = {"and", "the", "of", "for", "in", "a", "with", "india", "bengaluru", "bangalore", "pune",
        "hyderabad", "remote", "hybrid", "onsite", "yrs", "years", "to"}


def title_tokens(title: str | None) -> set[str]:
    words = []
    for w in db.norm(title).split():
        words += ABBREV.get(w, w).split()
    return {w for w in words if w not in STOP and not w.isdigit() or w in ("2", "3")}


def title_similarity(a: str | None, b: str | None) -> float:
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def already_applied(conn: sqlite3.Connection, job: sqlite3.Row) -> str | None:
    """Matches your application history by URL, or same company and a similar title."""
    key = db.company_key(job["company"])
    for h in conn.execute("SELECT * FROM applied_history").fetchall():
        where = f"{h['source'] or 'history'} {h['applied_on'] or ''}".strip()
        if h["url"] and db.canonical_url(h["url"]) == job["url"]:
            return f"same URL already in {where}"
        if db.company_key(h["company"]) == key and h["title"] \
                and title_similarity(h["title"], job["title"]) >= 0.6:
            return f"similar role '{h['title']}' already in {where}"
    return None


def duplicate_of(conn: sqlite3.Connection, job: sqlite3.Row) -> int | None:
    row = conn.execute(
        "SELECT id FROM jobs WHERE fingerprint=? AND id<? AND status NOT IN ('filtered_out','duplicate') ORDER BY id LIMIT 1",
        (job["fingerprint"], job["id"]),
    ).fetchone()
    return row["id"] if row else None


def recheck_history(conn: sqlite3.Connection) -> int:
    """History imported later can still catch jobs already shortlisted or prepared."""
    n = 0
    for job in conn.execute("SELECT * FROM jobs WHERE status IN ('qualified','shortlisted','scored_low','prepared')").fetchall():
        hit = already_applied(conn, job)
        if hit:
            db.set_status(conn, job["id"], "already_applied", hit)
            n += 1
    return n


def run(conn: sqlite3.Connection, search: dict[str, Any], companies: dict[str, Any]) -> dict[str, int]:
    """Apply every rule to jobs still in 'discovered'; passing jobs become 'qualified'."""
    counts: dict[str, int] = {}
    rechecked = recheck_history(conn)
    if rechecked:
        counts["already_applied"] = rechecked
    rows = conn.execute("SELECT * FROM jobs WHERE status='discovered' ORDER BY id").fetchall()
    for job in rows:
        exp_min, exp_max, exp_text = experience_range(job["description"])
        if exp_min is None and job["exp_min"] is not None:
            # The portal states it (Naukri "5-10 Yrs", Wellfound years fields); keep that.
            exp_min, exp_max, exp_text = job["exp_min"], job["exp_max"], job["experience_text"]
        conn.execute("UPDATE jobs SET exp_min=?, exp_max=?, experience_text=? WHERE id=?",
                     (exp_min, exp_max, exp_text, job["id"]))
        dup = duplicate_of(conn, job)
        if dup:
            db.set_status(conn, job["id"], "duplicate", f"same posting as job {dup}")
            counts["duplicate"] = counts.get("duplicate", 0) + 1
            continue
        applied = already_applied(conn, job)
        if applied:
            db.set_status(conn, job["id"], "already_applied", applied)
            counts["already_applied"] = counts.get("already_applied", 0) + 1
            continue
        checks = [
            company_ok(job["company"] or "", companies),
            (False, "posted by a staffing agency (portal flag)") if job["company_type"] == "staffing_agency"
            else (True, ""),
            title_ok(job["title"] or "", search),
            location_ok(job["location"] or "", job["description"], search),
            experience_ok(exp_min, exp_max, search),
            age_ok(job["posted_at"], search),
            salary_ok(job["notes"], search),
        ]
        failed = [reason for ok, reason in checks if not ok]
        if failed:
            db.set_status(conn, job["id"], "filtered_out", "; ".join(failed))
            counts["filtered_out"] = counts.get("filtered_out", 0) + 1
        else:
            db.set_status(conn, job["id"], "qualified", "passed hard filters")
            counts["qualified"] = counts.get("qualified", 0) + 1
    return counts
