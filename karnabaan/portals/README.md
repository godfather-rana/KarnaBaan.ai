# Portal extractors

Each `*.js` file is run by the Claude Code agent in a portal tab with Claude in Chrome's
`javascript_tool`, on a search-results page you are already signed in to. It reads the jobs the page
has already rendered (no extra requests), writes them as `KBJSON[...]KBEND` into an `<article id="kb-out">`
at the top of the page, and returns the count. The agent then calls `get_page_text`, saves the text to a
file, and runs `./kb ingest <file>`.

The extractors only read. They never click Apply.

| Portal | Search page | Description in results? |
|---|---|---|
| Naukri | `naukri.com/<keywords>-jobs-in-<cities>?experience=5&jobAge=7` | snippet only: open each job that passes `./kb filter` (`./kb need-jd`) |
| Wellfound | `wellfound.com/role/l/<role>/india` (and `/role/r/<role>` for remote) | yes, full |
| Instahyre | `instahyre.com/candidate/opportunities/?matching=true` | no: use `./kb need-jd` |
| Hirist | `hirist.com/k/<keyword>-jobs?minexp=4&maxexp=7` | skills tags only: use `./kb need-jd` |
