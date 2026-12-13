---
description: Daily job search, scoring, application prep and summary. Stops before every Submit.
---

Run Ameet's daily job-search workflow. Follow CLAUDE.md's hard rules throughout.

## 1. Employer boards (no browser)

```bash
./kb discover && ./kb filter
```

`discover` also reads the remote-job boards (Himalayas, Remotive, Remote OK) once; Remotive asks for at most ~4 calls a day, so don't run it repeatedly.

Optionally refresh the wider career-ops scan first (it covers ~16k company boards and takes a few minutes): `scripts/scan.sh`, then `./kb discover --no-boards` (needs a career-ops checkout; set CAREER_OPS_DIR).

## 2. Portals in Ameet's Chrome

Use Claude in Chrome (Ameet's real browser, already signed in). Open a new tab; never touch the other open tabs. If a portal shows a login page, a CAPTCHA or a "too many requests" notice, skip that portal and say so in the summary.

- **LinkedIn Jobs:** keywords `Senior Software Engineer Golang`, `Backend Engineer Go`, `SDE III distributed systems`;
  locations Pune, Bengaluru, Hyderabad, and India + Remote; Date posted: past week. For each fitting result, open it,
  read the full JD with get_page_text, and add it:
  `./kb add --url "<job url>" --company "<company>" --title "<title>" --location "<location>" --source linkedin --posted <YYYY-MM-DD> --recruiter "<name, title, profile URL if shown>" --jd-file <file>`.
- **Naukri, Wellfound, Instahyre, Hirist:** follow `/portals` (extractor → `./kb ingest` → `./kb filter` → descriptions for the survivors).

Then `./kb filter`. Stop at about 40 new jobs per portal per day.

## 3. Score

```bash
./kb score
```

This calls the Claude API (Ameet's API credit, roughly 2-4 US cents per job). If Ameet asks to avoid API spend, use `./kb score --export /tmp/to-score.json`, score each job yourself against SCORE_SCHEMA and the rubric in `karnabaan/llm.py`, write a JSON list of `{job_id, ...schema fields}`, and load it with `./kb score --import <file>`.

Jobs with no description are skipped; open them in the browser and use `./kb set-jd <id> --jd-file <file>`, then score again.

## 4. Prepare shortlisted jobs

```bash
./kb list --status shortlisted
./kb prepare <id>      # cover letter + answers, highest score first
./kb tailor <id>       # one-page tailored resume + one-page cover letter PDF from the master .tex (bullets unchanged, Meta Hydration pinned first)
./kb publish <id>      # push to your resume repo → applications/backend/<job id>-<company>-<title>/
```

Before step 2, run `git -C .resume-repo pull` and `./kb import-resume-repo .resume-repo` so roles already tailored there are skipped.

Read the printed `needs_user_input` list and `gaps_to_address_honestly` in `applications/<job>/application.json`.

## 5. Fill forms, stop before Submit

For each prepared job, follow `/apply <id>`. Do at most ~30 per day. Never click the final Submit without Ameet's yes for that job.

## 6. Referrals and follow-ups

```bash
./kb followups
```

- For each newly prepared job scoring 80+, run `/referrals <id>` (find people, draft, ask Ameet; never send without his yes).
- List referral threads due (send the ask to `connected` people, one nudge to silent ones) and applications
  due a follow-up, with the drafted text, so Ameet can approve or send them himself.

## 7. Report

```bash
./kb export && ./kb summary
```

Reply to Ameet with:
- the summary table (discovered, shortlisted, prepared, submitted after approval, rejected/unsuitable),
- the list waiting for approval, each with company, title, score, missing skills and any fields left blank,
- portals that were skipped and why,
- `NEEDS_USER_INPUT` fields that blocked forms today.

Then ask which applications to submit.
