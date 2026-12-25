"""Build PDFs on GitHub when this computer cannot run tectonic.

Windows Smart App Control blocks tectonic because it is unsigned. The private resume repo has a
"Build PDF" workflow that runs KarnaBaan's own page-fitting code on Linux; this module starts it
through the GitHub CLI (`gh`), waits, and downloads the result.
"""
from __future__ import annotations

import base64
import gzip
import json
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from . import config

WORKFLOW = "build-pdf.yml"
TIMEOUT = 600  # seconds, including time waiting for a runner
MAX_INPUT = 60_000  # GitHub caps workflow inputs at 65,535 characters in total


def _repo() -> str:
    url = config.load("resume.yml")["repo_url"]
    m = re.search(r"github\.com[/:]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if not m:
        raise SystemExit(f"Cannot build PDFs on GitHub: {url} is not a GitHub repository.")
    return m.group(1)


def _gh(*args: str, stdin: str | None = None) -> str:
    if not shutil.which("gh"):
        raise SystemExit("tectonic cannot run on this computer, and building on GitHub needs the GitHub CLI: "
                         "install it from https://cli.github.com, then run: gh auth login")
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       input=stdin, timeout=120)
    if r.returncode != 0:
        raise SystemExit(f"GitHub PDF build failed (gh {args[0]}): {(r.stderr or r.stdout).strip()[:1000]}")
    return r.stdout


def _find_run(repo: str, request_id: str) -> dict | None:
    out = _gh("api", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=30")
    return next((r for r in json.loads(out)["workflow_runs"] if request_id in (r["display_title"] or "")), None)


def build(mode: str, tex: str, tex_path: Path) -> tuple[Path, list[str], list[str]]:
    """Mode "resume" fits to one page, "plain" compiles as is. Writes the .tex and .pdf at tex_path."""
    repo = _repo()
    payload = base64.b64encode(gzip.compress(tex.encode("utf-8"))).decode()
    if len(payload) > MAX_INPUT:
        raise SystemExit("This document is too large to build on GitHub.")
    request_id = uuid.uuid4().hex
    print("Building the PDF on GitHub (tectonic cannot run here); this takes a minute or so ...", flush=True)
    _gh("workflow", "run", WORKFLOW, "--repo", repo, "--ref", "main", "--json",
        stdin=json.dumps({"request_id": request_id, "mode": mode, "tex": payload}))

    deadline = time.monotonic() + TIMEOUT
    run = None
    while time.monotonic() < deadline:
        time.sleep(4)
        run = _find_run(repo, request_id)
        if run and run["status"] == "completed":
            break
    else:
        where = run["html_url"] if run else f"https://github.com/{repo}/actions"
        raise SystemExit(f"The PDF build on GitHub did not finish in {TIMEOUT // 60} minutes: {where}")
    if run["conclusion"] != "success":
        raise SystemExit(f"The PDF build on GitHub ended with '{run['conclusion']}': {run['html_url']}")

    with tempfile.TemporaryDirectory() as tmp:
        _gh("run", "download", str(run["id"]), "--repo", repo, "--name", "pdf", "--dir", tmp)
        result = json.loads((Path(tmp) / "result.json").read_text(encoding="utf-8"))
        if result.get("error"):
            raise SystemExit(result["error"])
        pdf = tex_path.with_suffix(".pdf")
        shutil.copyfile(Path(tmp) / "document.tex", tex_path)
        shutil.copyfile(Path(tmp) / "document.pdf", pdf)
    return pdf, result["layout"], result["dropped"]
