# Pipeline statuses

See [HLD.md](HLD.md) for the state diagram and the apply sequence.

| Status | Set by | Meaning |
|---|---|---|
| discovered | `kb discover`, `kb add` | found, not yet filtered |
| qualified | `kb filter` | passed the hard rules, waiting for a score |
| filtered_out / duplicate / already_applied | `kb filter` | excluded, with the reason stored |
| scored_low / shortlisted | `kb score` | below / at or above the cutoff (75) |
| prepared | `kb prepare` | answers and cover letter written; then `tailor` and `publish` |
| awaiting_approval | `/apply` | form filled, stopped before Submit |
| approved | `kb approve` | you said yes in chat |
| submitted | `kb status <id> submitted` or the dashboard | confirmation seen; follow-up set 7 days out |
| interviewing / offer / rejected / skipped | you (dashboard or CLI) | later outcomes |

A job becomes `submitted` only after `approved`, unless you pass `--external` (you submitted it
yourself). The same URL, or the same company and a similar title from another portal, is never
applied to twice.
