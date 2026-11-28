---
description: Find AIT Pune alumni and ex-Druva people at a job's company, draft referral messages, and track them. Never sends anything without a yes.
argument-hint: <job id> [more job ids]
---

Find referral contacts for job(s) $ARGUMENTS. Follow CLAUDE.md's hard rules. Reading profiles and
searching is fine; **sending a connection request or message is Ameet's call, one by one.**

1. `./kb show <id>` and `./kb contacts --company "<company>"`. Skip people already tracked.
2. In Ameet's Chrome (Claude in Chrome), new tab, LinkedIn signed in. Search, in this order:
   - **AIT Pune alumni** at the company: `https://www.linkedin.com/school/<networks.college.linkedin_school>/people/`
     (from `config/referrals.yml`), then type the company in the alumni search box.
   - **Ex-Druva** at the company: People search for the company name, then the **Past company → Druva**
     filter (and Current company → the target). Keyword search "<company> Druva" is the fallback.
   - Only if both are empty: an engineering manager or senior engineer on the team, or a technical recruiter for India.
3. Prefer, in order: same team or function (backend / platform / infra) > senior engineers and managers >
   recruiters. Take at most 3 people per job. Skip anyone currently at Druva (Ameet's employer: keep the
   search private) and anyone whose profile says they don't give referrals.
4. Write what you found to a JSON file in the scratchpad and load it:
   `[{"name", "company", "title", "linkedin_url", "relation": "college|druva|other", "relation_detail": "2019 batch / Druva 2020-23", "job_id"}]`
   then `./kb contact-add-json <file>`. Copy names and titles exactly as shown; do not guess batch years.
5. `./kb referrals --job <id>` and `./kb referral <outreach id>` to read the drafts. Use
   `./kb referral-draft <outreach id> --llm` only if Ameet asks for a more personal message.
6. Show Ameet, per person: name, title, connection, profile link, and the connection note. Ask which to send.
7. For each one Ameet approves **by name**: open the profile, click Connect → Add a note, paste the note,
   and stop with the dialog open so Ameet can click Send, unless he explicitly said "send it" for that
   person. Then `./kb referral-status <outreach id> connect_sent`.
   LinkedIn limits: at most ~15 connection requests a day, ~80 a week, and a few personalised notes a month
   on free accounts. If LinkedIn shows a limit or warning, stop and tell Ameet.
8. On later runs, `./kb followups`: for `connected` threads, show the drafted ask; for threads due a nudge,
   show the nudge. Same approval rule. Record outcomes with `./kb referral-status <id> asked|replied|referred|declined|nudged`.
