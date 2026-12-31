# ADR 0234: phlo tidies tables and deletes old data itself

## Status

Accepted (2026-12-31). Amends [ADR 0083](0083-opt-in-data-retention.md) (point 6), [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) (point 8) and [ADR 0159](0159-one-schedule-that-makes-up-missed-days.md) (point 4): the orchestrator does not start these jobs any more.

- Decision owner: phlo project maintainers
- Applies to tidying tables and to retention, on every orchestrator.

## Context

Tidying every table and deleting old rows were jobs of the orchestrator. Dagster, Airflow and DBOS each had their own version of both, and each showed them among the user's loads and models. On a puddle without a worker they never ran. Since [ADR 0233](0233-phlo-keeps-its-own-timetable.md) phlo has a timetable for work like this.

## Decision

1. **Both are jobs of phlo's own timetable,** `tidy` and `old-data`. The orchestrators no longer have them.
2. **They run the commands that a person would run:** `phlo storage tidy --all` and `phlo retention run`. The commands still do their work in the orchestrator's container when there is one, because the project's code and packages are there.
3. **Tidying stays off** until `schedules.tidy` has a time. It deletes old versions, which a user may want to go back to.
4. **Deleting old data stays on,** every day at 03:17. It only touches tables with a retention policy, so the policy is the choice. `upkeep.old_data` changes the time or turns it off.
5. **The helper starts with the services in every project,** unless `helper: false` is set. It used to need the API or a backup schedule.
6. **A failure is an alert of its own kind,** `upkeep_failed`. The orchestrator used to send `run_failed` for it.
7. **With `phlo host`, the machine there does both.** It does not wake up for them, and does a missed one as soon as it is awake.

## Consequences

- Runs show the user's loads, models and exports, without these two jobs.
- With `helper: false`, nothing deletes old data until the user schedules `phlo retention run` themselves.
- Both jobs run alone: a change to the services waits until they are done, and they wait for it.

## Alternatives considered

- **Keep the jobs in the orchestrators and hide them.** Each orchestrator would need its own hiding, and the job would still take one of its places for runs.
- **Turn on deletion only when a policy exists.** The helper would have to load the project's code to know that. The command does so anyway and says when there is nothing to do.
