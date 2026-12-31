# ADR 0159: A project has one schedule, and it makes up missed days

## Status

Accepted (2026-12-24).

- Decision owner: phlo project maintainers
- Amended (2026-12-31): `phlo backfill --parallel` works on DBOS too, see decision 7. That it stayed with Dagster had no reason other than that nothing else offered it.
- Applies to `schedules` in `phlo.yaml`, `cron` on assets, `phlo backfill` and the adapters for Dagster, Airflow and DBOS.

## Context

The course on phlohouse.com wrote the same `cron` on five loads, on the models and on an export. After an outage of three days, a schedule loaded only yesterday, and a person had to see the gap and load the rest. A person also worked out `freshness_hours` from the `cron`, although the two say the same thing, and ran `phlo storage tidy` by hand. `phlo backfill` existed only with Dagster.

## Decision

1. **`schedules.cron` runs everything that has no `cron` of its own**, each asset after what it reads. An asset keeps its own `cron`. `cron="never"` keeps it out. An asset that watches its source, or that writes on its own (`isolated_write`), is left out too. Without `schedules.cron` nothing changes.
2. **A scheduled run loads the days that were missed**, oldest first, up to `catch_up_days` back (7; 0 turns it off). A day was missed when the schedule had a run for it, no run loaded it, and an earlier day was loaded. So a new project does not load days from before it began. Models that have no days run once, at the end.
3. **A scheduled table is late `late_after_hours` after its time** (2), if it was not loaded. `freshness_hours` on an asset still wins.
4. **`tidy` and `heartbeat` are schedules like the others.** They are off until someone sets them, because tidying deletes old versions, and a heartbeat sends a request out.
5. **The core decides and the adapters act.** `phlo.orchestrators.asset_schedules` and `phlo.orchestrators.platform_jobs` say which days were missed, what is late and what is due. Each adapter turns that into its own runs. No part of the core names an orchestrator.
6. **`phlo backfill` is a core command.** An adapter offers it with the function that builds its days. `--delay` stays with Dagster.
7. **On DBOS, `--parallel` overlaps the reading and not the writing.** A load says that it stages its source before it touches a table (`RunSpec.fetches_first`), and waits for its turn in between (`await_write_turn`). Its turn comes when every earlier day has ended, models included, so tables change in the same order as with one day at a time. A load that reads another table, and one that does not say this, waits for its day. The first day runs alone, because it makes the table whose columns the next ones are held against. The default is one day, since phlo does not know what a source can take.

## Consequences

- A project that was off loads up to seven more days on its next run. Each is a run of its own, so one bad day does not stop the others. A source that cannot give old days fails for those days, and the setting turns them off.
- With write-audit-publish, a missed day is published by itself, before the run of today.
- Alerts about late tables now come for every table with a schedule. Before, they came only for tables with `freshness_hours`.

## Alternatives considered

- **Let each orchestrator catch up in its own way.** Rejected: Airflow would run every missed time, Dagster only the last, and DBOS one, so the same project would hold different data.
- **Load every missing day since the first.** Rejected: a gap that somebody left on purpose would come back each night.
- **Let days write at the same time on DBOS.** Rejected: when two days hold the same row, the later one has to win, and a model of one day could see rows of the next.
- **Make a load start what reads it.** Rejected: a model with three loads would be built three times.
