# Setup

## Requirements

- macOS, Linux, or Windows with Git for Windows (run everything in Git Bash, not WSL: Claude in
  Chrome is not supported in WSL). Python 3.11+, git, curl
- Claude API access: `ANTHROPIC_API_KEY` in `.env`, or `ant auth login`
- For portal search and form filling: Claude Code with the Claude in Chrome extension,
  signed in to the same account, and Chrome logged in to the portals you use
- Optional: Node.js 18+ and a career-ops checkout for the wide ATS scan (`scripts/scan.sh`)

## Install

```bash
scripts/setup.sh
```

This creates `.venv`, installs `requirements.txt`, downloads tectonic into `.tools/`, and copies
`config/profile.example.yml` to `config/profile.yml` and `.env.example` to `.env`.

## Configure

| File | What to set |
|---|---|
| `config/profile.yml` | Your facts. Leave unknowns as `NEEDS_USER_INPUT`; the agent will ask. `./kb check` lists them. |
| `config/resume.yml` | `repo_url`, `master_tex`, `pinned_first` bullets, `header_links` |
| `config/search.yml` | Target titles, excluded words, skills, experience band, locations, cutoff |
| `config/companies.yml` | ATS boards to poll; services firms to exclude |

Clone your resume repo into `.resume-repo/` (gitignored) so `tailor` and `publish` can use it:

```bash
git clone -c core.longpaths=true https://github.com/<you>/resume.git .resume-repo
./kb import-resume-repo .resume-repo   # treat earlier tailored applications as already applied
```

Optional history import (CSV with `company,title,url,applied_on,source`):

```bash
./kb import-applied past-applications.csv
```

## PDFs on Windows

Smart App Control may block tectonic because it is unsigned, and it does not run on every Windows PC. `./kb tailor` and `./kb cover` then build the PDF
with the `Build PDF` workflow in your private resume repo, which takes a minute or two and needs the GitHub CLI
signed in (`gh auth login`). Mac and Linux build locally. The workflow uses this repo's `main` branch.

## Several computers

Private data syncs through a private git repo (`config/sync.yml`). `.env` is never synced; create it on each computer.

```bash
./kb sync --first-upload   # once, on the computer that has your real job data
./kb sync --setup          # once, on every other computer
```

After that `./kb` downloads newer data before each command and uploads changes after it. Offline work is
uploaded next time. If two computers changed data separately, `./kb` stops and asks you to run
`./kb sync --keep mine` or `./kb sync --keep theirs`; the other copy stays in the private repo's history.
After editing `config/profile.yml` by hand, run `./kb sync`. `KARNABAAN_AUTOSYNC=0` in `.env` turns the
automatic part off.

## Schedule

Run `/daily-run` from a Claude Code scheduled task each morning. The machine must be awake with
Chrome open. Nothing is ever submitted without your approval, so a scheduled run ends with a
summary and a list of applications waiting for you.
