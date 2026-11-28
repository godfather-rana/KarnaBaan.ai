"""Job sources that need no login: employer ATS APIs and the optional career-ops scan file.

LinkedIn, Naukri, Wellfound and Instahyre are searched by the Claude Code agent
in your own logged-in Chrome (see .claude/commands/daily-run.md); it adds what it
finds with `kb add`.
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
