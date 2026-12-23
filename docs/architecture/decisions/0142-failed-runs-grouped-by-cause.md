# ADR 0142: Failed runs are grouped by what broke

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to `phlo.runs.causes`, `phlo.runs.index`, `phlo.runs.lines`, `phlo_api.activity`, the `/api/v1/run-activity` routes, `/api/v1/runs/{run_id}/story`, `/api/v1/runs/{run_id}/lines`, and Observatory's Home, Runs and Logs pages.

## Context

Observatory listed runs, one row each. When one source is down in a lakehouse with hundreds of tables, that is dozens of failed rows that all mean the same thing, and dozens of runs to start again by hand. The cause was in the run journal, but each client library words it differently and names the table it was loading.

## Decision

1. **A failure has a reason with an id that does not depend on the table.** The reason is worked out from the cause the run journal already holds: the host that did not answer, the table or column that is missing, the file the code broke in, or else the message with names and numbers taken out. The same host is the same reason, whatever each client says about it.
2. **Core works it out, not the web page.** `phlo.runs.causes` holds the rules, so the API, the command line and the web page can not disagree.
3. **The orchestrator says which runs exist; the journal says why they failed.** Runs come from the orchestrator's read model, so they belong to the environment asked for, and this works on Dagster, Airflow and DBOS. A run whose process died before it wrote anything takes its reason from the orchestrator.
4. **A table is stopped until it loads.** Each reason counts its tables as still stopped, loading again, or loaded since. A reason with nothing left to load is shown as fixed.
5. **Starting them again is one request with one answer for each run.** It uses the existing retry of each run, with its permission check and idempotency key. The page tries one table first, so that a fix that did not work costs one run.
6. **Logs open at the error and use the whole page.** A line keeps its number in the whole log whatever is hidden.

## Consequences

- The API reads the journal once and then only what was added. It keeps the reasons and counts of recent runs in memory and forgets them when it restarts.
- Two different faults behind one host are one reason. The page shows what the latest one said.
- A run's page moved from `/pipelines/{job}/runs/{run}` to `/runs/{run}`, because a run does not always belong to a job.

## Alternatives considered

- **Group on the exact message.** Rejected: messages carry the table, the URL and the time.
- **Group on the exception type.** Rejected: every source that is down would be one group.
- **Let people write rules.** Rejected for now: nothing is grouped until someone has written them.
