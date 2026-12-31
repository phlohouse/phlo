# ADR 0234: phlo tidies tables and deletes old data itself

## Status

Accepted (2026-12-31). Amends [ADR 0083](0083-opt-in-data-retention.md) (point 6), [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) (point 8) and [ADR 0159](0159-one-schedule-that-makes-up-missed-days.md) (point 4): the orchestrator does not start these jobs any more.

- Decision owner: phlo project maintainers
- Applies to tidying tables and to retention, on every orchestrator.

## Context

Tidying every table and deleting old rows were jobs of the orchestrator. Dagster, Airflow and DBOS each had their own version of both, and each showed them among the user's loads and models. On a puddle, the stack without Docker, they never ran unless a worker was running. Since [ADR 0233](0233-phlo-keeps-its-own-timetable.md) phlo has a timetable for work like this.

## Decision

1. **Both are jobs of phlo's own timetable,** `tidy` and `old-data`. The orchestrators no longer have them.
2. **They run the commands that a person would run:** `phlo storage tidy --all` and `phlo retention run`. The commands still do their work in the orchestrator's container when there is one, because the project's code and packages are there.
3. **Tidying stays off** until `schedules.tidy` has a time. Tidying deletes old versions of tables, and a user may want to go back to them.
4. **Deleting old data stays on,** every day at 03:17. It only touches tables with a retention policy, so adding a policy is how the user chooses deletion. `upkeep.old_data` changes the time or turns it off.
5. **The helper starts with the services in every project,** unless `helper: false` is set. The helper is the small program that runs phlo's own jobs. Before, it started only for a project with the API or a backup schedule.
6. **A failure is an alert of its own kind,** `upkeep_failed`. Before, the orchestrator sent `run_failed` for it.
7. **With `phlo host`, the machine there does both.** It does not wake up for these jobs. It does a missed job as soon as it is awake.

## Consequences

- The list of runs shows the user's loads, models and exports, and not these two jobs.
- With `helper: false`, nothing deletes old data until the user schedules `phlo retention run` themselves.
- Neither job runs during a change to the services. The change waits until a running job is done, and a job that is due waits until the change is done.

## Alternatives considered

- **Keep the jobs in the orchestrators and hide them.** Each orchestrator would need its own hiding, and each job would still use one of the limited places that the orchestrator has for runs.
- **Turn on deletion only when a policy exists.** The helper would have to load the project's code to know whether a policy exists. The command loads the code anyway, and says when there is nothing to do.
