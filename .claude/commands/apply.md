---
description: Fill one prepared job application in Chrome and stop before the final Submit.
argument-hint: <job id>
---

Fill the application for job $ARGUMENTS. Follow CLAUDE.md's hard rules.

1. `./kb show $ARGUMENTS`. Continue only if the status is `prepared`. Read its `answers_path` JSON and cover letter.
2. In Ameet's Chrome (Claude in Chrome), open the job URL in a new tab and click through to the application form. If the page says this job was already applied to, run `./kb status $ARGUMENTS already_applied` and stop.
3. If the form needs an account, a login, a CAPTCHA, or an assessment, stop: `./kb status $ARGUMENTS prepared --note "blocked: <reason>"` and tell Ameet.
4. Fill each field only from `application.json` → `answers`:
   - Resume upload: `resume_path` (use the file-upload tool). Paths are relative to this repo; in older packs an absolute path may be from another computer, so use the same file under this repo.
   - Cover letter: upload the `*_Cover_Letter.pdf` in the job's folder; paste `cover_letter.md` only if the form has no file option. Never attach both.
   - Free-text questions not covered by `answers`: write a short truthful answer from `config/profile.yml` only. If the profile cannot answer it, leave it blank.
   - Any value `NEEDS_USER_INPUT`, or any field the profile cannot answer truthfully (visa, sponsorship, notice, salary, relocation, years per skill): stop and ask Ameet in chat before going further; record the answer in `config/profile.yml`.
   - Salary fields: only if required (see `ctc_policy`).
   - Optional demographic questions: choose "Prefer not to say" / "Decline".
   - **Portal one-click buttons are the final Submit.** Naukri "Apply" / "Quick apply", Instahyre "Apply now" /
     "Interested", and Wellfound "Send application" submit immediately. Never click them before Ameet's yes.
     For Naukri "Apply on company site", follow the link and fill the employer's form instead. Naukri's chatbot
     questionnaire appears after clicking Apply, so list its likely questions (notice, CTC, years of X) for Ameet
     up front, and answer them only after his yes and only from the profile.
5. Go through multi-step forms (Next / Continue / Review) but **do not click the final Submit / Apply / Send**.
6. Run `./kb status $ARGUMENTS awaiting_approval --note "<blank fields, if any>"`.
7. Tell Ameet: company, title, score, what you filled, what is blank and why, and ask "Submit this one?". Leave the tab open on the review page.
8. Only after Ameet says yes for this job: `./kb approve $ARGUMENTS`, click Submit, read the confirmation page, then `./kb status $ARGUMENTS submitted --recruiter "<recruiter if shown>"`. If no confirmation appears, say so and leave it `approved`.
