# KarnaBaan.ai

Local job-application pipeline. It searches, keeps roles scored 4.0 or higher out of 5, tailors an ATS resume, applies where a form can actually be submitted, pushes that resume to GitHub, and tracks status in a Google Sheet.

The cloned tools in the parent folder stay separate. This repo is the runner and the configuration.

## Decisions already set

- Minimum score: **4.0** (80% on the 1–5 scale).
- Model: Claude.
- Roles: Senior Software Engineer, Backend Engineer, Distributed Systems (Go, Kubernetes, AWS).
- Location: India, plus remote roles that allow working from India.
- Tailored PDFs: [godfather-rana/resume](https://github.com/godfather-rana/resume) under `tailored/`.
- Tracker: [Google Sheet](https://docs.google.com/spreadsheets/d/1fB-3rCPknMrauci4hnONTpdSoxA1WNymC3xnAx5BUIY/edit?usp=sharing). The pipeline writes early statuses. Grok writes interviewing, rejected, and offer.

Details live in [config/pipeline.yml](config/pipeline.yml). Setup status is in [docs/SETUP.md](docs/SETUP.md).

## What a run will do

1. Scan Greenhouse, Lever, Ashby, and Workable, plus LinkedIn, Naukri, Indeed, and the other Indian portals.
2. Drop anything below 4.0, and drop a remote role that cannot be done from India.
3. Fetch the full job description.
4. Write an ATS PDF and push it to the resume repo.
5. Submit on Greenhouse, Lever, Ashby, Workable, or portal Easy Apply.
6. Mark Workday, captchas, and unknown forms as `needs_human`.
7. Sync the sheet without overwriting a status Grok already set.

career-ops web (`http://localhost:3000` once that tool is running) is the local dashboard. The Google Sheet is the shared status board.
