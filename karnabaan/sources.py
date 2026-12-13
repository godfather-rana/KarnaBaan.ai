"""Job sources that need no login: employer ATS APIs, remote-job boards (Himalayas,
Remotive, Remote OK) and the optional career-ops scan file.

LinkedIn, Naukri, Wellfound, Instahyre and Hirist are searched by the Claude Code agent
in your own logged-in Chrome (see .claude/commands/portals.md); it loads what it
finds with `kb ingest`.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any

import httpx

from . import config

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; KarnaBaan personal job tracker)"}


def clean_html(text: str | None) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _iso(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):  # Lever: epoch millis
        return dt.datetime.fromtimestamp(value / 1000, dt.timezone.utc).date().isoformat()
    return str(value)[:10]


def greenhouse(client: httpx.Client, slug: str) -> list[dict[str, Any]]:
    r = client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})
    r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        out.append({
            "source": "greenhouse",
            "company": re.sub(r"\s+(job board|careers?|jobs)$", "", (j.get("company_name") or slug), flags=re.I),
            "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""),
            "url": j.get("absolute_url", ""),
            "description": clean_html(j.get("content")),
            "posted_at": _iso(j.get("first_published") or j.get("updated_at")),
        })
    return out


def lever_text(j: dict[str, Any]) -> str:
    """Lever puts the JD in plain or HTML fields depending on how it was authored."""
    body = j.get("descriptionPlain") or clean_html(j.get("description") or j.get("descriptionBody"))
    lists = "\n".join(f"{x.get('text', '')}\n{clean_html(x.get('content'))}" for x in j.get("lists", []))
    extra = j.get("additionalPlain") or clean_html(j.get("additional"))
    return "\n\n".join(filter(None, [body, lists, extra]))


def lever(client: httpx.Client, slug: str) -> list[dict[str, Any]]:
    r = client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
    r.raise_for_status()
    out = []
    for j in r.json():
        cats = j.get("categories") or {}
        locs = cats.get("allLocations") or [cats.get("location") or ""]
        out.append({
            "source": "lever",
            "company": slug,
            "title": j.get("text", ""),
            "location": "; ".join(l for l in locs if l) + (f" ({j['workplaceType']})" if j.get("workplaceType") else ""),
            "url": j.get("hostedUrl", ""),
            "description": lever_text(j),
            "posted_at": _iso(j.get("createdAt")),
        })
    return out


def ashby(client: httpx.Client, slug: str) -> list[dict[str, Any]]:
    r = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        if j.get("isListed") is False:
            continue
        secondary = [s.get("location", "") for s in (j.get("secondaryLocations") or []) if isinstance(s, dict)]
        loc = "; ".join(filter(None, [j.get("location", "")] + secondary))
        if j.get("isRemote"):
            loc += " (Remote)"
        out.append({
            "source": "ashby",
            "company": slug,
            "title": j.get("title", ""),
            "location": loc,
            "url": j.get("jobUrl", ""),
            "description": j.get("descriptionPlain") or clean_html(j.get("descriptionHtml")),
            "posted_at": _iso(j.get("publishedAt")),
        })
    return out


FETCHERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}


def fetch_boards(boards: dict[str, list[str]]) -> tuple[list[dict[str, Any]], list[str]]:
    jobs: list[dict[str, Any]] = []
    errors: list[str] = []
    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        for ats, slugs in boards.items():
            fetch = FETCHERS.get(ats)
            if not fetch:
                errors.append(f"unknown ATS {ats}")
                continue
            for slug in slugs or []:
                try:
                    jobs += fetch(client, slug)
                except Exception as e:  # one dead board must not stop the run
                    errors.append(f"{ats}:{slug}: {e}")
    return jobs, errors


# --- Remote-job boards -------------------------------------------------------
# Each keeps only roles a person living in India can take. The location becomes
# "Remote (<where>)" so filters.location_ok and scoring judge it like any other.

def _remote_location(regions: list[str]) -> str:
    regions = [r.strip() for r in regions if r and r.strip() and r.strip().lower() != "remote"]
    if not regions:
        return "Remote (Worldwide)"
    if any(r.lower() == "india" for r in regions):
        others = len(regions) - 1
        return "Remote (India)" if not others else f"Remote (India + {others} other countries)"
    return f"Remote ({', '.join(regions)})"


def _utc(tz: float) -> str:
    return f"UTC{tz:+g}"


def himalayas(client: httpx.Client, queries: list[str], pages: int) -> list[dict[str, Any]]:
    out = []
    for q in queries:
        for page in range(1, pages + 1):
            r = client.get("https://himalayas.app/jobs/api/search",
                           params={"q": q, "country": "India", "sort": "recent", "page": page})
            r.raise_for_status()
            jobs = r.json().get("jobs") or []
            for j in jobs:
                desc = clean_html(j.get("description"))
                tz = j.get("timezoneRestrictions") or []
                # Overlap with Indian hours matters: say which timezones they want.
                if tz and 5.5 not in tz:
                    desc = f"Timezone required: {', '.join(_utc(t) for t in tz)}.\n\n{desc}"
                if j.get("minSalary") and j.get("maxSalary"):
                    desc = (f"Listed pay: {j.get('currency', '')} {j['minSalary']}-{j['maxSalary']} "
                            f"{j.get('salaryPeriod') or ''}.\n\n{desc}")
                posted = j.get("pubDate")
                out.append({
                    "source": "himalayas",
                    "company": j.get("companyName", ""),
                    "title": j.get("title", ""),
                    "location": _remote_location(j.get("locationRestrictions") or []),
                    "url": j.get("applicationLink") or j.get("guid") or "",
                    "description": desc,
                    "posted_at": _iso(int(posted) * 1000) if str(posted or "").isdigit() else _iso(posted),
                })
            if len(jobs) < 20:
                break
    return out


def remotive(client: httpx.Client, categories: list[str]) -> list[dict[str, Any]]:
    # Remotive asks for at most ~4 calls a day; the daily run makes one per category.
    out = []
    for cat in categories:
        r = client.get("https://remotive.com/api/remote-jobs", params={"category": cat})
        r.raise_for_status()
        for j in r.json().get("jobs", []):
            where = j.get("candidate_required_location") or ""
            out.append({
                "source": "remotive",
                "company": (j.get("company_name") or "").strip(),
                "title": j.get("title", ""),
                "location": _remote_location([x for x in re.split(r"[,/]", where)]),
                "url": j.get("url", ""),
                "description": clean_html(j.get("description")),
                "posted_at": _iso(j.get("publication_date")),
            })
    return out


def _fix_mojibake(text: str) -> str:
    """Remote OK sends UTF-8 that was decoded as Latin-1 once ("â" for an em dash)."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def remoteok(client: httpx.Client, tags: list[str]) -> list[dict[str, Any]]:
    out = []
    for tag in tags:
        r = client.get("https://remoteok.com/api", params={"tag": tag})
        r.raise_for_status()
        for j in r.json()[1:]:  # item 0 is the legal notice
            where = (j.get("location") or "").strip()
            out.append({
                "source": "remoteok",
                "company": _fix_mojibake(j.get("company", "")),
                "title": _fix_mojibake(j.get("position", "")),
                "location": _remote_location([where]) if where else "Remote",
                "url": j.get("url", ""),
                "description": _fix_mojibake(clean_html(j.get("description"))),
                "posted_at": _iso(j.get("date")),
            })
    return out


def fetch_remote_boards(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    jobs: list[dict[str, Any]] = []
    errors: list[str] = []
    calls = {
        "himalayas": lambda c, v: himalayas(c, v.get("queries", []), int(v.get("pages", 1))),
        "remotive": lambda c, v: remotive(c, v.get("categories", [])),
        "remoteok": lambda c, v: remoteok(c, v.get("tags", [])),
    }
    with httpx.Client(headers=HEADERS, timeout=40, follow_redirects=True) as client:
        for name, opts in (cfg or {}).items():
            if name not in calls or not opts or opts.get("enabled") is False:
                continue
            try:
                found = calls[name](client, opts)
                # Same posting under several search words: keep one.
                seen = {j["url"] for j in jobs}
                jobs += [j for j in found if j["url"] and j["url"] not in seen and not seen.add(j["url"])]
            except Exception as e:
                errors.append(f"{name}: {e}")
    return jobs, errors


def career_ops_scan(path: Path = config.CAREER_OPS_SCAN) -> list[dict[str, Any]]:
    """Offers from `scripts/scan.sh` (career-ops scan-ats-full over ~16k boards)."""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for o in data.get("offers", []):
        evidence = o.get("geographyEvidence") or {}
        out.append({
            "source": f"career-ops:{o.get('source') or 'ats'}",
            "company": o.get("company", ""),
            "title": o.get("title", ""),
            "location": o.get("location", ""),
            "url": o.get("url", ""),
            # The scan keeps only the first part of the JD; the full one is fetched later.
            "description": evidence.get("description") if isinstance(evidence, dict) else None,
            "posted_at": _iso(o.get("postedAt")),
        })
    return out


def fetch_description(url: str) -> str | None:
    """Full JD for a single ATS posting URL, when the URL is a known ATS."""
    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url) or \
            re.search(r"gh_jid=(\d+)", url)
        if m and m.lastindex == 2:
            r = client.get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}")
            if r.is_success:
                return clean_html(r.json().get("content"))
        m = re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", url)
        if m:
            r = client.get(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")
            if r.is_success:
                return lever_text(r.json())
        m = re.search(r"jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})", url)
        if m:
            r = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}")
            if r.is_success:
                for j in r.json().get("jobs", []):
                    if m.group(2) in (j.get("jobUrl") or ""):
                        return j.get("descriptionPlain") or clean_html(j.get("descriptionHtml"))
    return None
