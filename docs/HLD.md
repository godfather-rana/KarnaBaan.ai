# High-level design

## Goals

- Apply to fewer, better-matched roles: every application is scored, tailored and reviewed.
- Keep a human in the loop at the only irreversible step: submitting.
- Never fabricate: every claim traces back to the master resume or the private profile.
- Run locally. Personal data never leaves the machine except to the Claude API (for scoring and
  drafting) and to your own private GitHub repositories (resume, and synced data if you set it up).

## Components

```mermaid
flowchart TB
  subgraph Local["Your Mac"]
    direction TB
    CLI["./kb CLI<br/>karnabaan/cli.py"]
    AG["Claude Code agent<br/>CLAUDE.md + .claude/commands"]
    CH["Chrome (your sessions)<br/>via Claude in Chrome"]
    DB[("data/karnabaan.db")]
    FS["applications/&lt;job&gt;/<br/>resume · cover letter · answers"]
    TEX["tectonic<br/>(.tools/)"]
    WEB["Dashboard<br/>dashboard.py + web/index.html"]
  end
  subgraph Remote
    API["Claude API"]
    GH["GitHub resume repo"]
    BOARDS["ATS board APIs<br/>+ remote boards (Himalayas, Remotive, Remote OK)"]
    PORT["Job portals"]
  end
  AG -->|runs| CLI
  AG -->|drives| CH --> PORT
  CLI --> BOARDS
  CLI <--> DB
  CLI --> API
  CLI --> TEX --> FS
  CLI -->|git push| GH
  WEB <--> DB
  WEB --> FS
```

| Component | Responsibility | Notes |
|---|---|---|
| `sources.py` | Fetch postings from Greenhouse, Lever, Ashby; import the career-ops scan; fetch a full JD for a URL | Public APIs, no auth |
| `portals/*.js` | Read-only extractors run in your Chrome on Naukri, Wellfound, Instahyre pages; output loaded by `./kb ingest` | Read what the page already rendered; no extra requests |
| `filters.py` | Title, location, experience, age, company-type rules; dedupe; history match | Deterministic, no LLM cost |
| `llm.py` | Score (rubric JSON), draft cover letter and answers, plan resume tailoring | Structured outputs, prompt caching, refusal fallback |
| `tailor.py` | Render tailored LaTeX, validate, fit to one page, build cover letter PDF, publish to git | Bullet text is never edited |
| `db.py` | Schema, status lifecycle, audit events, URL canonicalisation | SQLite |
| `referrals.py` | Contacts, one referral thread per (job, person), template drafts, follow-up dates | Never sends anything |
| `dashboard.py` | Local JSON API and file downloads | Bound to 127.0.0.1 |
| Agent playbooks | Portal search in Chrome, form filling, approval gate | `.claude/commands/*.md` |

## Pipeline and statuses

```mermaid
stateDiagram-v2
  [*] --> discovered
  discovered --> filtered_out: hard rule failed
  discovered --> duplicate: same company + title
  discovered --> already_applied: in history
  discovered --> qualified
  qualified --> scored_low: score < 75 or ineligible
  qualified --> shortlisted: score >= 75
  shortlisted --> prepared: ./kb prepare + tailor + publish
  prepared --> awaiting_approval: /apply filled the form
  awaiting_approval --> approved: you said yes
  approved --> submitted: confirmation page seen
  awaiting_approval --> submitted: you submitted yourself
  submitted --> interviewing
  interviewing --> offer
  submitted --> rejected
  interviewing --> rejected
  shortlisted --> skipped
```

## Apply sequence

```mermaid
sequenceDiagram
  participant You
  participant Agent as Claude Code agent
  participant KB as ./kb
  participant Chrome
  participant Site as Employer ATS
  participant GH as Resume repo

  Agent->>KB: prepare / tailor / publish <id>
  KB->>GH: push resume, cover letter, JD, notes
  Agent->>KB: show <id> (status must be prepared)
  Agent->>Chrome: open application form
  Chrome->>Site: load form
  Agent->>You: unknown fields? (visa, notice, years…)
  You-->>Agent: answers (saved to profile.yml)
  Agent->>Chrome: fill fields, upload resume + cover letter PDFs
  Agent->>KB: status <id> awaiting_approval
  Agent->>You: summary of the filled form, "Submit this one?"
  You-->>Agent: yes
  Agent->>KB: approve <id>
  Agent->>Chrome: click Submit, read confirmation
  Agent->>KB: status <id> submitted (follow-up +7 days)
```

## Referral threads

```mermaid
stateDiagram-v2
  [*] --> to_contact: /referrals or dashboard adds a person
  to_contact --> connect_sent: you send the connection note
  connect_sent --> connected: they accept
  connected --> asked: you send the referral ask
  asked --> replied
  asked --> referred
  replied --> referred
  asked --> no_response: one nudge after 5 days, closed after 12
  connect_sent --> no_response
  replied --> declined
```

Messages come from `config/referrals.yml` templates filled with profile facts (or Claude with the same
no-invention rule). Connection notes are capped at 300 characters.

## Data model

| Table | Key columns |
|---|---|
| `jobs` | `url` (canonical, unique), `fingerprint` (company + title), `status`, `score`, `score_json`, `missing_skills`, `exp_min/exp_max`, `resume_path`, `cover_letter_path`, `answers_path`, `resume_url`, `follow_up_date`, `submitted_at` |
| `events` | `job_id`, `at`, `action`, `detail`: the audit trail shown as the dashboard timeline |
| `contacts` | `name`, `company_key`, `linkedin_url` (canonical, unique), `relation` (college / druva / other), `relation_detail` |
| `outreach` | `job_id` + `contact_id` (unique), `status`, three drafted messages, `sent_at`, `next_follow_up`, `follow_ups` |
| `applied_history` | Past applications imported from CSV or from the resume repo; used for dedupe |

## Resume tailoring guarantees

1. Claude returns only a plan: a summary line, bullet order per role, and skill order.
2. Code applies the plan to the master `.tex`. Bullets are moved, never rewritten.
3. The summary is rejected (master summary kept) if it contains a number or bolded term that is not in the master.
4. Bullets listed in `pinned_first` always lead their role.
5. The PDF is compiled and checked for one page; layout tightens in small steps, and only then
   does the least relevant unpinned bullet get dropped (reported in `tailoring.json`).

## Cost

Scoring runs at low effort on Claude Opus 5.5 with the profile cached: roughly 2–4 US cents per job.
A cover letter plus tailoring plan is roughly 10–15 cents per shortlisted job. Hard filters run
first, so only plausible jobs reach the API.
