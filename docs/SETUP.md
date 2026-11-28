# Setup

## Requirements

- macOS or Linux, Python 3.11+, git, curl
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
git clone https://github.com/<you>/resume.git .resume-repo
./kb import-resume-repo .resume-repo   # treat earlier tailored applications as already applied
```

Optional history import (CSV with `company,title,url,applied_on,source`):

```bash
./kb import-applied past-applications.csv
```

## Schedule

Run `/daily-run` from a Claude Code scheduled task each morning. The machine must be awake with
Chrome open. Nothing is ever submitted without your approval, so a scheduled run ends with a
summary and a list of applications waiting for you.
