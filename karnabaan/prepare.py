"""Builds the application pack for a shortlisted job: resume choice, cover letter,
and screening answers taken only from config/profile.yml."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

from . import config

NEEDS = config.NEEDS_INPUT


def slug(*parts: str) -> str:
    s = "-".join(p for p in parts if p)
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:80]


def choose_resume(profile: dict[str, Any], focus: str | None) -> dict[str, Any]:
    resumes = profile.get("resumes", [])
    if not resumes:
        raise SystemExit("No resume in config/profile.yml → resumes")
    for r in resumes:
        if focus and focus in r.get("use_for", []):
            return r
    return resumes[0]


def standard_answers(profile: dict[str, Any], job: Any) -> dict[str, Any]:
    """Answers that never need Claude. Unknowns stay NEEDS_USER_INPUT."""
    c = profile["candidate"]
    cur = profile["current"]
    a = profile.get("application_answers", {})
    edu = (profile.get("education") or [{}])[0]
    years = profile.get("skills", {}).get("years", {})

    def ctc(key: str) -> Any:
        if a.get("disclose_ctc") == "never":
            return "Prefer to discuss later"
        value = a.get(key)
        return f"{value} LPA" if isinstance(value, (int, float)) else (value or NEEDS)

    return {
        "first_name": c.get("first_name"),
        "last_name": c.get("last_name"),
        "full_name": c.get("full_name"),
        "email": c.get("email"),
        "phone": c.get("phone"),
        "current_location": c.get("location"),
        "linkedin": c.get("linkedin", NEEDS),
        "github": c.get("github", NEEDS),
        "portfolio": c.get("portfolio", NEEDS),
        "leetcode": c.get("leetcode", NEEDS),
        "hackerrank": c.get("hackerrank", NEEDS),
        "website_other": c.get("portfolio", NEEDS),
        "current_company": cur.get("company"),
        "current_title": cur.get("title"),
        "total_experience_years": cur.get("total_experience_years"),
        "highest_education": f"{edu.get('degree')}, {edu.get('institute')} ({str(edu.get('end', ''))[:4]})",
        "cgpa": edu.get("cgpa"),
        "notice_period": a.get("notice_period", NEEDS),
        "last_working_day": a.get("last_working_day", NEEDS),
        "currently_serving_notice": a.get("currently_serving_notice", NEEDS),
        "current_ctc": ctc("current_ctc_lpa"),
        "expected_ctc": ctc("expected_ctc_lpa"),
        "ctc_policy": "Fill only when the form requires it" if a.get("disclose_ctc") == "only_when_required" else a.get("disclose_ctc"),
        "authorised_to_work_in_india": a.get("work_authorization_india", NEEDS),
        "requires_sponsorship": a.get("requires_sponsorship", NEEDS),
        "willing_to_relocate": a.get("willing_to_relocate", NEEDS),
        "open_to_hybrid_onsite": a.get("open_to_hybrid_onsite", NEEDS),
        "years_golang": years.get("golang", NEEDS),
        "years_cpp": years.get("cpp", NEEDS),
        "years_python": years.get("python", NEEDS),
        "years_aws": years.get("aws", NEEDS),
        "years_docker": years.get("docker", NEEDS),
        "years_kubernetes": years.get("kubernetes", NEEDS),
        "years_llm_rag": years.get("llm_rag", NEEDS),
        "gender": a.get("gender", "decline_to_answer"),
        "date_of_birth": a.get("date_of_birth", "decline_to_answer"),
        "disability": a.get("disability", "decline_to_answer"),
        "veteran_status": a.get("veteran_status", "decline_to_answer"),
        "how_did_you_hear": a.get("how_did_you_hear", NEEDS),
        "any_other_question": "Answer only from profile.yml; otherwise leave blank and ask Ameet",
    }


def write_pack(job: Any, profile: dict[str, Any], score: dict[str, Any] | None,
               drafted: dict[str, Any] | None) -> dict[str, Any]:
    folder = config.APPLICATIONS / slug(job["company"], job["title"], dt.date.today().isoformat())
    folder.mkdir(parents=True, exist_ok=True)
    resume = choose_resume(profile, (score or {}).get("focus"))
    answers = standard_answers(profile, job)
    if drafted:
        answers["why_this_company"] = drafted.get("why_this_company", NEEDS)
        answers["why_this_role"] = drafted.get("why_this_role", NEEDS)
    unknown = sorted(k for k, v in answers.items() if v == NEEDS)

    cover_path = None
    if drafted and drafted.get("cover_letter"):
        cover_path = folder / "cover_letter.md"
        cover_path.write_text(drafted["cover_letter"].strip() + "\n", encoding="utf-8")

    pack = {
        "job_id": job["id"],
        "company": job["company"],
        "title": job["title"],
        "url": job["url"],
        "match_score": job["score"],
        "missing_skills": (score or {}).get("missing_skills", []),
        "resume_version": resume["id"],
        "resume_path": Path(resume["path"]).as_posix(),
        "cover_letter_path": f"applications/{folder.name}/{cover_path.name}" if cover_path else None,
        "answers": answers,
        "needs_user_input": unknown,
        "claims_used": (drafted or {}).get("claims_used", []),
        "gaps_to_address_honestly": (drafted or {}).get("gaps_to_address_honestly", []),
        "rule": "Stop before the final Submit. Ameet approves every submission.",
    }
    answers_path = folder / "application.json"
    answers_path.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"folder": folder, "answers_path": answers_path, "cover_path": cover_path,
            "resume_version": resume["id"], "needs_user_input": unknown}
