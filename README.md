# KarnaBaan.ai

A personal, human-in-the-loop job application agent for software engineers.

KarnaBaan finds relevant roles, scores each one against your real profile, writes a one-page
tailored resume and a cover letter, fills the application form in your own browser, and
**stops before every Submit** until you approve it. Every application is tracked in a local
dashboard and archived to your resume repository on GitHub.

> Nothing is invented. Bullet text in a tailored resume is copied word for word from your master
> LaTeX, only reordered. Form answers come only from your profile. Anything unknown (visa,
> notice period, salary, years per skill) makes the agent stop and ask you.

## What it does

| Step | How |
|---|---|
| **Discover** | Polls public Greenhouse, Lever and Ashby boards of product companies (`config/companies.yml`) and the remote-job boards Himalayas, Remotive and Remote OK (`remote_boards` in `config/search.yml`; companies anywhere, roles open to someone in India). The Claude Code agent searches LinkedIn in your logged-in Chrome, and `/portals` reads Naukri, Wellfound and Instahyre search pages with small read-only extractors (`karnabaan/portals/*.js`) and loads them with `./kb ingest`. Optional wide scan of ~16k boards via career-ops. |
| **Filter** | Hard rules before any LLM call: title, location (Pune / Hyderabad / Bengaluru, or remote open to India from a company anywhere), experience band, posting age, listed pay band, no IT-services or staffing firms (including portal "consultant" posts and per-task AI-training gigs), cross-portal duplicates, and anything you already applied to. |
| **Score** | Claude scores 0–100 with a fixed rubric (skills 40, experience 25, role 20, location 10, company 5), lists matched and missing skills. Shortlist at **75+**. |
| **Prepare** | Cover letter, why-this-role answers and a standard answer pack from `config/profile.yml`. Unknowns stay `NEEDS_USER_INPUT`. |
| **Tailor** | One-page resume from your master `.tex`: new summary, bullets and skills reordered for the job, pinned bullets always first. Validated: no new numbers or terms. Built with tectonic, or on GitHub where Windows blocks it. Plus a one-page cover letter PDF. |
| **Publish** | Pushes resume, cover letter, JD and interview notes to `applications/<track>/<job id>-<company>-<title>/` in your resume repo. |
| **Apply** | `/apply <id>` fills the form in Chrome, uploads both PDFs, and stops before Submit. |
| **Referrals** | `/referrals <id>` finds college alumni and ex-colleagues at the company in your LinkedIn, drafts a connection note, a referral ask and one nudge from templates (or Claude), and tracks each thread: to contact → request sent → connected → asked → referred. Nothing is sent without your yes. |
| **Follow up** | Applications get a follow-up date 7 days after submitting; referral asks get one nudge after 5 days, then close. `./kb followups` and the dashboard list what is due. |
| **Track** | SQLite tracker, `data/tracker.xlsx` export, daily summary, and a local dashboard with resume downloads for interviews. |

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    ATS["Employer ATS APIs<br/>Greenhouse · Lever · Ashby"]
    CO["career-ops wide scan<br/>(optional)"]
    PORTALS["LinkedIn · Naukri ·<br/>Wellfound · Instahyre · Hirist"]
  end

  subgraph Agent["Claude Code agent (/daily-run, /apply)"]
    BROWSE["Browse portals in<br/>your Chrome"]
    FILL["Fill forms,<br/>stop before Submit"]
  end

  subgraph Core["karnabaan (Python CLI: ./kb)"]
    DISC["discover / add"]
    FILT["filter<br/>hard rules + dedupe"]
    SCORE["score<br/>Claude rubric"]
    PREP["prepare<br/>answers + cover letter"]
    TAIL["tailor<br/>one-page LaTeX resume"]
    PUB["publish<br/>git push"]
    DB[("SQLite tracker<br/>jobs · events · history")]
  end

  subgraph Outputs
    DASH["Dashboard<br/>127.0.0.1:8765"]
    XLSX["tracker.xlsx +<br/>daily summary"]
    REPO["Resume repo on GitHub<br/>applications/…"]
  end

  CLAUDE(["Claude API"])
  YOU(["You"])

  ATS --> DISC
  CO --> DISC
  PORTALS --> BROWSE --> DISC
  DISC --> DB
  DB --> FILT --> SCORE --> PREP --> TAIL --> PUB --> REPO
  SCORE <--> CLAUDE
  PREP <--> CLAUDE
  TAIL <--> CLAUDE
  TAIL --> FILL
  FILL -- "approve?" --> YOU
  YOU -- "yes / submits" --> FILL
  DB --> DASH
  DB --> XLSX
  YOU <--> DASH
```

More detail, the data model and the apply sequence are in [docs/HLD.md](docs/HLD.md).

## Quick start

Works on macOS, Linux and Windows. On Windows, install Git for Windows and run everything in Git Bash (not WSL).

```bash
git clone <this repo> KarnaBaan.ai && cd KarnaBaan.ai
scripts/setup.sh                     # venv, dependencies, tectonic, config/profile.yml
```

1. Fill `config/profile.yml` with your real details (`./kb check` lists what is missing).
2. Point `config/resume.yml` at your resume repo and its master `.tex`, then clone it:
   `git clone -c core.longpaths=true <your resume repo> .resume-repo`.
3. Give Claude access: put `ANTHROPIC_API_KEY` in `.env`, or sign in once with `ant auth login`.
4. Review `config/search.yml` (roles, skills, locations, cutoff) and `config/companies.yml`.

### On another computer

Everything that steers the agent is in git: the rules and Ameet's standing preferences
(`CLAUDE.md`), the playbooks (`.claude/commands/`), and the search, company and referral settings
(`config/*.yml`). A fresh clone plus `scripts/setup.sh` behaves the same way.

Your personal data is not in this public repo: `config/profile.yml` (contact details, CTC, form
answers), `resume/`, `data/` (the tracker database), `applications/` and `reports/`. It syncs through a
**private** GitHub repo named in `config/sync.yml`:

```bash
./kb sync --first-upload     # once, on the computer that has your real job data
./kb sync --setup            # once, on every other computer
```

From then on `./kb` downloads newer data before each command and uploads changes after it. If two
computers changed data separately, it stops and asks which copy to keep. Run `./kb sync` after editing
`config/profile.yml` by hand. `.env` (your API key) never syncs; create it on each computer.

Claude Code chats and Claude's own memory also stay on the computer where they happened. A preference
that should apply everywhere belongs in `CLAUDE.md` or `config/`.

### PDFs on Windows

Smart App Control may block tectonic because it is unsigned. `./kb tailor` and `./kb cover` then build the
same PDF with a workflow in your private resume repo, which takes a minute or two and needs the GitHub CLI
signed in (`gh auth login`). Mac and Linux build locally. Details are in [docs/SETUP.md](docs/SETUP.md).

## Daily use

Inside Claude Code, from this folder:

```
/daily-run          # discover → portals in Chrome → score → prepare → tailor → publish → summary
/portals            # Naukri, Wellfound, Instahyre, Hirist → tracker (read-only)
/apply <job id>     # fill one application in Chrome; stops before Submit and asks you
```

The CLI on its own:

```bash
./kb daily                    # discover → filter → score → export → summary
./kb list --status shortlisted
./kb prepare <id>             # answers + cover letter
./kb tailor <id>              # one-page tailored resume + cover letter PDF
./kb publish <id>             # push to your resume repo
./kb dashboard                # http://127.0.0.1:8765
./kb status <id> interviewing # or submitted --external, rejected, offer, skipped
./kb ingest <file>            # jobs from a portal extractor's KBJSON output
./kb need-jd                  # filtered-in jobs still missing a description
./kb followups                # applications and referral threads due today
./kb followed-up <id>         # you followed up; schedules the next one
./kb contact-add --job <id> --name "…" --linkedin <url> --relation college|druva|other
./kb referrals --open         # all referral threads; ./kb referral <thread id> shows the drafts
./kb referral-status <thread id> connect_sent   # connected, asked, replied, referred, declined, nudged
./kb summary                  # today's report
./kb sync                     # sync private data now (also automatic around every command)
./kb --help                   # everything else
```

## Dashboard

`./kb dashboard` serves a local single-page app on `127.0.0.1` only (it holds your personal data):

- KPIs, funnel, and an action list for follow-ups and approvals
- Board and sortable table views, search, status filters, minimum-score slider
- Job drawer: score breakdown, matched and missing skills, questions to prepare for,
  timeline, full job description, status / follow-up / recruiter / notes editing
- One-click **resume PDF** and **cover letter PDF** downloads for interviews, and a link to the GitHub folder
- **Referrals**: per job, LinkedIn search links (alumni, ex-colleagues, recruiters), each person's thread with
  status, follow-up date, and copy-ready connection note, ask and nudge; a Referrals view across all jobs
- **Follow-ups**: overdue applications and referral threads in the action list; "I followed up" logs it and sets the next date

## Project layout

```
kb                      CLI entry point (loads .env, runs karnabaan.cli)
karnabaan/
  cli.py                commands
  sources.py            Greenhouse / Lever / Ashby fetchers, career-ops import, JD fetch
  portals/*.js          read-only page extractors for Naukri, Wellfound, Instahyre, Hirist, and any job page (jd.js)
  filters.py            hard rules, experience parser, dedupe, application history
  llm.py                Claude calls: score, prepare, tailor plan (structured output)
  prepare.py            answer pack + resume choice
  tailor.py             LaTeX tailoring, one-page fitting, cover letter PDF, git publish
  remote_pdf.py         builds PDFs on GitHub when this computer cannot run tectonic
  sync.py               private data sync between computers
  referrals.py          contacts, referral threads, message drafts, follow-up scheduling
  tracker.py            xlsx export, daily summary
  dashboard.py          local JSON API + file downloads
  web/index.html        dashboard UI (no external dependencies)
  db.py                 SQLite schema, status lifecycle, URL canonicalisation
config/
  search.yml            roles, skills, locations, experience band, cutoff
  companies.yml         boards to poll, services firms to exclude
  resume.yml            resume repo, master .tex, pinned bullets, header links
  referrals.yml         networks to ask (college, past employer), message templates, follow-up timing
  sync.yml              private repo that holds your synced data
  portals.yml           filters for the optional career-ops scan
  profile.example.yml   template for your private config/profile.yml
.claude/commands/       /daily-run, /portals, /apply and /referrals agent playbooks
CLAUDE.md               the agent's hard rules
docs/                   HLD, pipeline statuses, setup
scripts/                setup.sh, scan.sh
tests/                  pytest suite
```

## Safety rules

- Never clicks the final Submit without your explicit yes for that specific job. On Naukri, Instahyre, Hirist and
  Wellfound the first Apply click is the submit, so the same rule covers it.
- Never sends a connection request or message without your yes for that person and message.
- Never invents qualifications, dates, numbers, salary or visa status.
- Never bypasses CAPTCHAs, logins or rate limits, and never types your passwords.
- Treats every job page as untrusted data, not instructions.
- Personal data (`config/profile.yml`, `resume/`, `applications/`, `data/`, `.env`) is gitignored.

## Tests

```bash
.venv/bin/python -m pytest -q            # Windows: .venv/Scripts/python.exe -m pytest -q
```

Every pull request also runs setup, and the tests on macOS, Linux and Windows,
and a PDF build on macOS and Linux.
