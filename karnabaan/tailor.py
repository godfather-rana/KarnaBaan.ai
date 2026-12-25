"""Tailored resume per job, built from the master LaTeX in the resume repo.

Claude may only (1) rewrite the one-line summary, (2) reorder the existing bullets
inside each role, and (3) reorder the existing skill lists. Bullet text is copied
from the master unchanged, so no achievement can be invented or altered. The
summary is checked: every number and every bolded term must already appear in
the master.
"""
from __future__ import annotations

import datetime as dt
import functools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import config, db

ITEM_RE = re.compile(r"(\\resumeItem\{(?P<title>[^}]*)\}\s*\{(?P<body>(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\})", re.S)
LIST_RE = re.compile(r"\\resumeItemListStart(?P<inner>.*?)\\resumeItemListEnd", re.S)
SUMMARY_RE = re.compile(r"(\\textbf\{Summary:\}\s*)(?P<text>.+?)(\n)")
SKILL_RE = re.compile(r"(\\textbf\{(?P<kind>Proficient|Familiar)\}\{:\s*)(?P<list>[^}]*)(\}\})")


def resume_cfg() -> dict[str, Any]:
    return config.load("resume.yml")


def repo_dir() -> Path:
    return (config.ROOT / resume_cfg()["local_clone"]).resolve()


def master_tex() -> str:
    path = repo_dir() / resume_cfg()["master_tex"]
    if not path.exists():
        raise SystemExit(f"Master resume not found at {path}. Clone {resume_cfg()['repo_url']} to {repo_dir()}.")
    return path.read_text(encoding="utf-8")


def split_body(tex: str) -> tuple[str, str]:
    """Preamble (macro definitions) and document body; only the body is edited."""
    i = tex.index("\\begin{document}")
    return tex[:i], tex[i:]


def parse(tex: str) -> dict[str, Any]:
    _, tex = split_body(tex)
    lists = []
    for m in LIST_RE.finditer(tex):
        lists.append([i.group("title") for i in ITEM_RE.finditer(m.group("inner"))])
    skills = {m.group("kind").lower(): [s.strip() for s in m.group("list").split(",")] for m in SKILL_RE.finditer(tex)}
    summary = SUMMARY_RE.search(tex)
    return {"lists": lists, "skills": skills, "summary": summary.group("text") if summary else ""}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d[\d,.]*\+?", text.replace("\\", "")))


def _bold_terms(text: str) -> list[str]:
    return re.findall(r"\\textbf\{([^}]*)\}", text)


def validate_summary(summary: str, master: str) -> list[str]:
    problems = []
    flat_master = master.lower()
    for n in _numbers(summary):
        if n.rstrip(".,") not in master:
            problems.append(f"number '{n}' is not in the master resume")
    for term in _bold_terms(summary):
        plain = term.replace("\\", "").lower()
        if plain not in flat_master.replace("\\", ""):
            problems.append(f"term '{term}' is not in the master resume")
    if len(summary) > 520:
        problems.append("summary longer than 520 characters")
    if re.search(r"(?<!\\)[%&#$]", summary):
        problems.append("unescaped LaTeX special character")
    return problems


def _ordered(original: list[str], wanted: list[str]) -> list[str]:
    """Wanted order, restricted to existing items, with any omitted ones appended."""
    seen = [w for w in wanted if w in original]
    seen = list(dict.fromkeys(seen))
    return seen + [o for o in original if o not in seen]


def render(master: str, plan: dict[str, Any], company: str, title: str) -> str:
    preamble, tex = split_body(master)
    preamble = preamble.replace("\\usepackage[pdftex]{hyperref}", "\\usepackage{hyperref}")
    preamble = re.sub(r"^% Master:.*$", f"% Tailored: {company} - {title}", preamble, count=1, flags=re.M)
    links = resume_cfg().get("header_links") or {}
    if links:
        extra = "".join(f" \\textbar{{}} \\href{{{url}}}{{{name}}}" for name, url in links.items())
        tex = re.sub(r"(\\href\{https://github\.com/[^}]*\}\{Github\})", lambda m: m.group(1) + extra, tex, count=1)
    if plan.get("summary"):
        tex = SUMMARY_RE.sub(lambda m: m.group(1) + plan["summary"] + m.group(3), tex, count=1)

    def skills(m: re.Match) -> str:
        kind = m.group("kind").lower()
        original = [s.strip() for s in m.group("list").split(",")]
        order = _ordered(original, plan.get(f"{kind}_skills", []))
        return m.group(1) + ", ".join(order) + m.group(4)
    tex = SKILL_RE.sub(skills, tex)

    orders = plan.get("bullet_orders", [])
    idx = 0

    def reorder(m: re.Match) -> str:
        nonlocal idx
        inner = m.group("inner")
        items = {i.group("title"): i.group(1) for i in ITEM_RE.finditer(inner)}
        wanted = orders[idx] if idx < len(orders) else []
        idx += 1
        order = _ordered(list(items), wanted)
        pinned = [t for t in resume_cfg().get("pinned_first", []) if t in items]
        order = pinned + [t for t in order if t not in pinned]
        indent = "\n        "
        body = indent + indent.join(items[t] for t in order) + "\n      "
        return "\\resumeItemListStart" + body + "\\resumeItemListEnd"
    tex = LIST_RE.sub(reorder, tex)
    return preamble + tex


# Layout-only tightening steps, applied in order until the PDF is one page.
FIT_STEPS = [
    "\\addtolength{\\topmargin}{-0.08in}\\addtolength{\\textheight}{0.16in}",
    "\\linespread{0.97}",
    "\\titlespacing*{\\section}{0pt}{5pt}{3pt}",
    "\\addtolength{\\topmargin}{-0.07in}\\addtolength{\\textheight}{0.14in}",
    "\\linespread{0.94}",
]


def page_count(pdf: Path) -> int:
    from pypdf import PdfReader
    return len(PdfReader(str(pdf)).pages)


def fit_one_page(tex: str, tex_path: Path, orders: list[list[str]]) -> tuple[Path, list[str], list[str]]:
    """Compile; while over one page, tighten layout, then drop the lowest-ranked bullet."""
    if not engine_runs():
        from . import remote_pdf
        return remote_pdf.build("resume", tex, tex_path)
    applied: list[str] = []
    dropped: list[str] = []
    preamble, body = split_body(tex)
    while True:
        tex_path.write_text(preamble + "".join(s + "\n" for s in applied) + body, encoding="utf-8")
        pdf = compile_pdf(tex_path)
        if page_count(pdf) <= 1:
            return pdf, applied, dropped
        if len(applied) < len(FIT_STEPS):
            applied.append(FIT_STEPS[len(applied)])
            continue
        # Last resort: remove the last (least relevant) bullet from the longest role list.
        lists = [m for m in LIST_RE.finditer(body)]
        target = max(lists, key=lambda m: len(list(ITEM_RE.finditer(m.group("inner")))), default=None)
        items = list(ITEM_RE.finditer(target.group("inner"))) if target else []
        if len(items) <= 2:
            raise SystemExit("Cannot fit the resume on one page without removing core content.")
        pinned = set(resume_cfg().get("pinned_first", []))
        candidates = [i for i in items if i.group("title") not in pinned]
        last = candidates[-1]
        dropped.append(last.group("title"))
        inner = target.group("inner").replace(last.group(1), "", 1)
        body = body[:target.start("inner")] + inner + body[target.end("inner"):]


def engine_path() -> Path:
    engine = (config.ROOT / resume_cfg()["latex_engine"]).resolve()
    if not engine.exists():
        engine = engine.with_name(engine.name + ".exe")  # Windows
    return engine


@functools.cache
def engine_runs() -> bool:
    """False when tectonic is installed but does not work on this Windows PC (Smart App Control blocks it, or a
    system library is missing); PDFs are then built on GitHub."""
    engine = engine_path()
    if os.name != "nt" or not engine.exists():
        return True  # a missing engine gets compile_pdf's own message
    try:
        return subprocess.run([str(engine), "--version"], capture_output=True, timeout=60).returncode == 0
    except OSError:
        return False


def compile_pdf(tex_path: Path) -> Path:
    if not engine_runs():
        from . import remote_pdf
        return remote_pdf.build("plain", tex_path.read_text(encoding="utf-8"), tex_path)[0]
    engine = engine_path()
    if not engine.exists():
        raise SystemExit(f"LaTeX engine missing at {engine}. Run: scripts/setup.sh")
    r = subprocess.run([str(engine), "-X", "compile", tex_path.name], cwd=tex_path.parent,
                       capture_output=True, text=True, timeout=300)
    pdf = tex_path.with_suffix(".pdf")
    if r.returncode != 0 or not pdf.exists():
        raise SystemExit("LaTeX build failed:\n" + "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "rror" in l)[:2000])
    return pdf


def job_portal_id(job: Any) -> str:
    url = job["url"]
    for pat in (r"linkedin\.com/jobs/view/(\d+)", r"gh_jid=(\d+)", r"/jobs/(\d{5,})", r"lever\.co/[^/]+/([0-9a-f]{8})",
                r"ashbyhq\.com/[^/]+/([0-9a-f]{8})", r"naukri\.com/.*?-(\d{9,})", r"(\d{7,})"):
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return f"kb{job['id']}"


def file_stem(company: str, title: str) -> str:
    words = re.sub(r"[^A-Za-z0-9 ]+", " ", f"{company} {title}").split()
    return "Ameet_Kumar_Rana_" + "_".join(w[:1].upper() + w[1:] for w in words[:9]) + "_Resume"


def tailor(job: Any, profile: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    master = master_tex()
    problems = validate_summary(plan.get("summary", ""), master)
    if problems:
        # Keep the master summary rather than ship an unverified claim.
        plan = {**plan, "summary": None}
    tex = render(master, plan, job["company"], job["title"])
    folder = config.APPLICATIONS / (Path(job["answers_path"]).parent.name if job["answers_path"] else
                                    f"{db.norm(job['company']).replace(' ', '-')}-{job['id']}")
    folder.mkdir(parents=True, exist_ok=True)
    stem = file_stem(job["company"], job["title"])
    tex_path = folder / f"{stem}.tex"
    pdf, layout, dropped = fit_one_page(tex, tex_path, plan.get("bullet_orders", []))
    for junk in folder.glob(f"{stem}.*"):
        if junk.suffix not in (".tex", ".pdf"):
            junk.unlink()
    (folder / "tailoring.json").write_text(json.dumps(
        {**plan, "summary_rejected": problems, "one_page_layout_steps": layout, "dropped_to_fit": dropped},
        indent=2), encoding="utf-8")
    return {"tex": tex_path, "pdf": pdf, "summary_problems": problems, "layout": layout, "dropped": dropped,
            "version": f"tailored-{dt.date.today().isoformat()}"}


def publish(job: Any, score: dict[str, Any] | None) -> dict[str, str]:
    """Copy the tailored resume, JD, cover letter and notes into the resume repo and push."""
    cfg = resume_cfg()
    repo = repo_dir()
    folder = config.ROOT / Path(job["resume_path"]).parent if job["resume_path"] else None
    if not folder or not folder.exists():
        raise SystemExit("Run ./kb tailor first.")
    track = cfg["track_for_focus"].get((score or {}).get("focus"), cfg["track_for_focus"]["default"])
    name = f"{job_portal_id(job)}-{db.norm(job['company']).replace(' ', '')}-{db.norm(job['title']).replace(' ', '-')}"[:90].rstrip("-")
    dest = repo / "applications" / track / name
    dest.mkdir(parents=True, exist_ok=True)

    run = lambda *args: subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    run("pull", "--rebase", "--quiet")

    for old in [*dest.glob("*_Resume.*"), *dest.glob("*_Cover_Letter.pdf")]:  # replace earlier builds, including renamed ones
        run("rm", "-q", "--ignore-unmatch", str(old.relative_to(repo)))
        old.unlink(missing_ok=True)
    for f in [*folder.glob("*_Resume.*"), *folder.glob("*_Cover_Letter.pdf")]:
        if f.suffix in (".pdf", ".tex"):
            shutil.copy2(f, dest / f.name)
    cover = folder / "cover_letter.md"
    if cover.exists():
        shutil.copy2(cover, dest / "cover-letter.md")
    s = score or {}
    (dest / "jd.md").write_text(
        f"# {job['company']} - {job['title']}\n\n"
        f"- Job ID: {job_portal_id(job)}\n- Source: {job['source']}\n- URL: {job['url']}\n"
        f"- Location: {job['location']}\n- Posted: {job['posted_at'] or 'unknown'}\n- Found: {job['first_seen']}\n"
        f"- Experience asked: {s.get('experience_required') or job['experience_text'] or 'not stated'}\n"
        f"- Match score: {job['score']}/100\n- Matched: {', '.join(s.get('matched_skills', []))}\n"
        f"- Gaps: {', '.join(s.get('missing_skills', [])) or 'none listed'}\n\n"
        f"## Fit\n\n{s.get('rationale', '')}\n\n## JD text (as captured {job['first_seen']})\n\n{job['description'] or ''}\n",
        encoding="utf-8")
    notes = dest / "interview-notes.md"
    if not notes.exists():
        notes.write_text(
            f"# {job['company']} {job['title']} - interview notes\n\n## Fit\n"
            + "".join(f"- {m}\n" for m in s.get("matched_skills", []))
            + "\n## Gaps\n" + "".join(f"- {m}\n" for m in s.get("missing_skills", []))
            + "\n## Prep\n- \n\n## Rounds\n- \n", encoding="utf-8")

    rel = dest.relative_to(repo)
    run("add", str(rel))
    msg = f"Add tailored application {job_portal_id(job)}: {job['company']} {job['title']}"
    commit = run("commit", "-m", msg)
    if commit.returncode != 0 and "nothing to commit" not in commit.stdout + commit.stderr:
        raise SystemExit(f"git commit failed: {commit.stderr or commit.stdout}")
    push = run("push", "--quiet")
    if push.returncode != 0:
        raise SystemExit(f"git push failed: {push.stderr}")
    return {"folder": rel.as_posix(), "url": f"{cfg['github_web']}/{rel.as_posix()}"}


COVER_TEMPLATE = r"""\documentclass[letterpaper,11pt]{article}
\usepackage[margin=0.9in]{geometry}
\usepackage{hyperref}
\usepackage{parskip}
\pagestyle{empty}
\begin{document}
{\Large\textbf{<<NAME>>}}\\[2pt]
<<CONTACT>>\\
<<LINKS>>

\vspace{8pt}
<<DATE>>

\textbf{Re: <<ROLE>>, <<COMPANY>>}

<<BODY>>
\end{document}
"""


def _latex_escape(text: str) -> str:
    repl = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
            "{": r"\{", "}": r"\}", "~": r"$\sim$", "^": r"\^{}"}
    return "".join(repl.get(ch, ch) for ch in text)


def build_cover_pdf(job: Any, profile: dict[str, Any]) -> Path | None:
    """One-page cover letter PDF from the reviewed cover_letter.md, same name style as the resume."""
    if not job["cover_letter_path"]:
        return None
    md = config.ROOT / job["cover_letter_path"]
    if not md.exists():
        return None
    c = profile["candidate"]
    links = [(n, c.get(k)) for n, k in (("LinkedIn", "linkedin"), ("GitHub", "github"), ("Portfolio", "portfolio"),
                                        ("LeetCode", "leetcode"), ("HackerRank", "hackerrank"))
             if c.get(k) and c.get(k) != config.NEEDS_INPUT]
    body = "\n\n".join(_latex_escape(par.strip()) for par in md.read_text(encoding="utf-8").split("\n\n") if par.strip())
    tex = (COVER_TEMPLATE
           .replace("<<NAME>>", _latex_escape(c["full_name"]))
           .replace("<<CONTACT>>", _latex_escape(f"{c['email']} | {c['phone']} | {c['location']}"))
           .replace("<<LINKS>>", " \\textbar{} ".join(f"\\href{{{u}}}{{{n}}}" for n, u in links))
           .replace("<<DATE>>", dt.date.today().strftime("%d %B %Y"))
           .replace("<<ROLE>>", _latex_escape(job["title"]))
           .replace("<<COMPANY>>", _latex_escape(job["company"]))
           .replace("<<BODY>>", body))
    stem = file_stem(job["company"], job["title"]).replace("_Resume", "_Cover_Letter")
    tex_path = md.parent / f"{stem}.tex"
    tex_path.write_text(tex, encoding="utf-8")
    pdf = compile_pdf(tex_path)
    if page_count(pdf) > 1:
        raise SystemExit(f"Cover letter for job {job['id']} runs past one page; shorten {md}.")
    tex_path.unlink()
    return pdf
