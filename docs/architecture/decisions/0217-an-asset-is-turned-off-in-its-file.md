# ADR 0217: An asset is turned off in the project's files

## Status

Accepted (2026-12-28).

- Decision owner: Phlo project maintainers
- Applies to `descriptions/`, `phlo.orchestrators.turned_off`, `phlo assets`, `POST /api/v1/turned-off`, everything that starts or plans a run on DBOS, Dagster and Airflow, everything that asks whether a table is late, and Observatory's pages about tables and jobs.
- Follows [ADR 0215](0215-a-limit-is-set-where-it-shows.md), which put the limit for a late table in the same file.

## Context

People could pause a schedule, and nothing more. What a pause covered depended on the orchestrator: every asset with the same `cron` on DBOS, every one with any `cron` on Dagster, one asset or many on Airflow. The pause was kept in the orchestrator's database, so it was lost with it. A paused asset still ran from a backfill, a watch, a selection with `+`, or by hand. To stop one asset for a while, someone had to change its code.

## Decision

1. **`descriptions/<table>.yml` may have `turned_off: true`.** `phlo assets off` and Observatory write it as a change, with the same review and undo as an owner. It isn't called `off`, because YAML reads a bare `off` as false.
2. **Core applies it, and not each orchestrator.** When assets are registered, one that is off loses its `cron`, its `watch` and its freshness limit, and gets the tag `phlo/turned_off`. Its table, its place in the graph and its checks stay. What it had is kept in its metadata, so that its schedule can still be shown.
3. **A selection leaves it out, and a name is refused.** `*`, a group, a kind, a tag and what `+` reaches go on without it and say so. Naming it, by hand or through the API, is refused with the command that turns it on.
4. **The file is read again right before an asset writes.** So it is not written by a run that was already waiting, or by a server that has not reloaded. If nothing else is left in that step, it stops and says why. A private try of a changed model may still build it, because that writes to a copy.
5. **What reads its table goes on, with the last data.** Observatory says so on the pages of those tables.
6. **A job is off when everything in it is.** Turning a job off turns off each asset in it. There is no second list of jobs, so nothing can say that a job is on while its assets are off.

## Consequences

- It works the same on every orchestrator, survives a new database, and shows in Git who did it.
- An orchestrator's own pages show the asset without its schedule once it has read the project again. The assets are left out of runs before that.
- On DBOS, Airflow, and Dagster with write-audit-publish, a job whose assets are all off is gone from the orchestrator. Observatory lists those assets under **Turned off**, with the button that turns them on.
- After an asset is turned on, its next scheduled run also loads the days it missed, up to `schedules.catch_up_days`.

## Alternatives considered

- **Widen the pause.** Rejected: it lives in the orchestrator's database, and each orchestrator pauses something else.
- **An argument in the code, such as `enabled=False`.** Rejected: Observatory never writes Python (ADR 0215), and `cron="never"` already covers an asset that only a person should run.
- **Stop everything built from it too.** Rejected: one source that is down for a week would stop every report. Someone who wants that can turn off `orders+`.
