"""Exports the tracker spreadsheet and the daily summary."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config

COLUMNS = [
    ("ID", "id", 6),
    ("Company", "company", 22),
    ("Job title", "title", 40),
    ("Job URL", "url", 45),
    ("Location", "location", 28),
    ("Experience requirement", "experience", 18),
    ("Match score", "score", 10),
    ("Missing skills", "missing_skills", 30),
    ("Date found", "first_seen", 12),
    ("Posted", "posted_at", 12),
    ("Application status", "status", 18),
    ("Status reason", "status_reason", 40),
    ("Resume version", "resume_version", 16),
    ("Cover letter", "cover_letter_path", 30),
    ("Recruiter details", "recruiter", 26),
    ("Follow-up date", "follow_up_date", 13),
    ("Submitted at", "submitted_at", 20),
    ("Source", "source", 16),
    ("Notes", "notes", 30),
]

STATUS_FILL = {
    "shortlisted": "FFF4CE", "prepared": "FFE8B3", "awaiting_approval": "FFD27F",
    "approved": "D6ECFF", "submitted": "C8E6C9", "interviewing": "A5D6A7",
    "offer": "81C784", "rejected": "F8BBBB",
}


def _experience(row: sqlite3.Row) -> str:
    if row["exp_min"] is None:
        return ""
    if row["exp_max"] is None:
        return f"{row['exp_min']:g}+ yrs"
    return f"{row['exp_min']:g}-{row['exp_max']:g} yrs"


def _missing(row: sqlite3.Row) -> str:
    try:
        return ", ".join(json.loads(row["missing_skills"] or "[]"))
    except json.JSONDecodeError:
        return row["missing_skills"] or ""


def export_xlsx(conn: sqlite3.Connection, path: Path = config.TRACKER_XLSX) -> Path:
    wb = Workbook()
    sheets = {
        "Pipeline": "status IN ('shortlisted','prepared','awaiting_approval','approved','submitted','interviewing','offer','rejected')",
        "All jobs": "1=1",
    }
    for i, (name, where) in enumerate(sheets.items()):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = name
        ws.append([c[0] for c in COLUMNS])
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="37474F")
        rows = conn.execute(
            f"SELECT * FROM jobs WHERE {where} ORDER BY COALESCE(score,-1) DESC, first_seen DESC, id DESC"
        ).fetchall()
        for row in rows:
            values = []
            for _, key, _ in COLUMNS:
                if key == "experience":
                    values.append(_experience(row))
                elif key == "missing_skills":
                    values.append(_missing(row))
                else:
                    values.append(row[key])
            ws.append(values)
            fill = STATUS_FILL.get(row["status"])
            if fill:
                ws.cell(ws.max_row, 11).fill = PatternFill("solid", fgColor=fill)
            ws.cell(ws.max_row, 4).hyperlink = row["url"]
        for idx, (_, _, width) in enumerate(COLUMNS, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width
        for r in ws.iter_rows(min_row=2):
            for cell in r:
                cell.alignment = Alignment(vertical="top", wrap_text=cell.column in (3, 8, 12, 19))
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = ws.dimensions
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def daily_summary(conn: sqlite3.Connection, day: str | None = None) -> tuple[str, Path]:
    day = day or dt.date.today().isoformat()

    def q(sql: str, *args: object) -> list[sqlite3.Row]:
        return conn.execute(sql, args).fetchall()

    found = q("SELECT * FROM jobs WHERE first_seen=?", day)
    shortlisted = q("SELECT * FROM jobs WHERE first_seen=? AND score IS NOT NULL AND status NOT IN ('scored_low','filtered_out','duplicate') ORDER BY score DESC", day)
    events = lambda action: q(
        "SELECT j.* FROM events e JOIN jobs j ON j.id=e.job_id WHERE e.action=? AND substr(e.at,1,10)=? GROUP BY j.id",
        action, day)
    prepared = events("status:prepared")
    awaiting = q("SELECT * FROM jobs WHERE status='awaiting_approval' ORDER BY score DESC")
    submitted = events("status:submitted")
    rejected = q("SELECT * FROM jobs WHERE first_seen=? AND status IN ('filtered_out','scored_low','duplicate','already_applied','skipped')", day)
    open_short = q("SELECT * FROM jobs WHERE status IN ('shortlisted','prepared') ORDER BY score DESC")
    followups = q("SELECT * FROM jobs WHERE follow_up_date IS NOT NULL AND follow_up_date<=? AND status IN ('submitted','interviewing')", day)

    def line(r: sqlite3.Row, extra: str = "") -> str:
        score = f"{r['score']}/100 · " if r["score"] is not None else ""
        return f"- [{r['id']}] {score}**{r['company']}** — {r['title']} ({r['location'] or 'n/a'}) {extra}\n  {r['url']}"

    reasons: dict[str, int] = {}
    for r in rejected:
        key = r["status"] if r["status"] != "filtered_out" else (r["status_reason"] or "filtered").split(";")[0]
        reasons[key] = reasons.get(key, 0) + 1

    md = [f"# KarnaBaan daily summary — {day}", ""]
    md += ["| Jobs discovered | Shortlisted (≥ cutoff) | Applications prepared | Waiting for your approval | Submitted after approval | Rejected / unsuitable |",
           "|---|---|---|---|---|---|",
           f"| {len(found)} | {len(shortlisted)} | {len(prepared)} | {len(awaiting)} | {len(submitted)} | {len(rejected)} |", ""]
    md.append("## Waiting for your approval")
    md += [line(r) for r in awaiting] or ["- none"]
    md.append("\n## Shortlisted, not yet prepared or filled")
    md += [line(r, f"· {r['status']}") for r in open_short] or ["- none"]
    md.append("\n## Shortlisted today")
    md += [line(r) for r in shortlisted] or ["- none"]
    md.append("\n## Submitted today")
    md += [line(r) for r in submitted] or ["- none"]
    md.append("\n## Follow-ups due")
    md += [line(r, f"· follow up {r['follow_up_date']}") for r in followups] or ["- none"]
    from . import referrals
    due_refs = [o for o in referrals.rows(conn, due_only=True) if o["status"] in referrals.OPEN]
    md.append("\n## Referral outreach to act on")
    md += [f"- [{o['id']}] {o['name']} ({o['relation']}) · {o['company']} — {o['job_title']} · {o['status']} → {referrals.next_action(o)}"
           for o in due_refs] or ["- none"]
    md.append("\n## Rejected or unsuitable today, by reason")
    md += [f"- {k}: {v}" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])] or ["- none"]
    text = "\n".join(md) + "\n"
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    path = config.REPORTS / f"daily-{day}.md"
    path.write_text(text, encoding="utf-8")
    return text, path
