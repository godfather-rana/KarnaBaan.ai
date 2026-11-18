# Pipeline

Not implemented yet. This is the contract the runner will follow.

```mermaid
flowchart TD
  scanBoards[career-ops boards]
  scanPortals[portal search]
  merge[dedupe]
  score[Claude score]
  gate{score at least 4}
  fetchJd[save full JD]
  tailor[ATS PDF]
  github[push to resume repo]
  route{form type}
  ats[Greenhouse Lever Ashby Workable]
  portal[Easy Apply]
  human[needs_human]
  sheet[Google Sheet]
  grok[Grok updates later status]
  scanBoards --> merge
  scanPortals --> merge
  merge --> score --> gate
  gate -->|no| sheet
  gate -->|yes| fetchJd --> tailor --> github --> route
  route -->|employer ATS| ats --> sheet
  route -->|LinkedIn Naukri Indeed| portal --> sheet
  route -->|captcha account or unknown| human --> sheet
  grok --> sheet
```

Employer-board search comes from career-ops in the parent folder. Portal search and Easy Apply come from job-apply-mcp. This repo does not vendor those codebases.

A row is `submitted` only after the confirmation page is read. The same job URL is never applied twice. A status Grok set to interviewing, rejected, or offer is never overwritten.
