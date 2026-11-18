# Setup

Captured on 18 Nov 2026 from the machine this project was created on.

## Runtimes

System `node` is still v18.17.1 and system `python3` is still 3.9.6. The versions this project needs are installed beside them:

| Tool | Location | Version |
|---|---|---|
| Node.js | `~/.local/bin/node` | v22.23.5 |
| Python | `uv python find 3.11` | 3.11.14 |
| uv | `~/.local/bin/uv` | used only to install Python |
| origin | `~/.local/bin/origin` | Cursor-hosted git |

`~/.local/bin` was not on `PATH`. A line was added to `~/.zshrc` so new terminals find these first. Open a new terminal, then `node --version` should print v22.23.5.

Git is 2.39.3. The GitHub CLI is not installed. Homebrew and nvm are not installed and are not required.

## Still needed from you

These could not be finished while you were away:

1. **Claude API key.** Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. `.env` is not committed.
2. **GitHub login** for [godfather-rana/resume](https://github.com/godfather-rana/resume). The repo is not readable from this machine yet (GitHub rejected unauthenticated access). After login, confirm whether tailored PDFs belong in `tailored/` or in a folder that already exists.
3. **Master CV file** inside that resume repo. The repo URL is recorded. The exact filename is not, because the repo could not be listed.
4. **Google Sheet access** for the pipeline and for Grok. The sheet already exists. Writing rows and colors needs the Sheets connection signed in, and Grok's Google account needs edit access.
5. **Portal logins**, later, one time in the browser, before the first Easy Apply run. Not required to create this repo.

## Location rule

You selected India, plus remote roles that allow India. Onsite roles in Dubai or Singapore are not included. Say so if that should change.

## Score

Filter is 4.0 out of 5. Roles below that are recorded and not tailored or submitted.
