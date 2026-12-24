# ADR 0152: A project has one time zone, for its days and its schedules

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Applies to `timezone` in `phlo.yaml`, daily partitions, `cron` and `phlo settings`.

## Context

A daily partition started at midnight in London for everybody. The zone was a constant in the core, and nothing could change it. A `cron` was read in UTC on every orchestrator. From March to October the two were an hour apart, and for a team in New York or Tokyo a day of data was never their own day.

`PartitionSpec` has a field for a time zone, but none of the packages that make assets fills it in.

## Decision

1. **`timezone` in `phlo.yaml` is the time zone of the project.** A day starts at midnight there, and every schedule that Phlo runs goes by its clock: assets, notebooks, retention, table maintenance and the times on Observatory's Settings page.
2. **It is UTC until someone chooses.** Phlo cannot know where a team works. UTC is the same for everyone and has no clock changes.
3. **The core answers what the zone is, and the orchestrator adapters ask.** Packages that make assets still leave the field empty, so a new one gets it right by itself. `PartitionSpec.timezone` wins for the asset that sets it.
4. **No run is lost or doubled when the clocks change.** A run at a repeated time happens once, the second time, and an hourly schedule keeps to every real hour. A run at a skipped time starts after the gap. Dagster starts it right after, and the scheduler for DBOS now does the same. Airflow starts it as much later as the clock jumped, so 01:30 becomes 02:30. That is Airflow's own rule, and Phlo leaves it alone.
5. **A name is checked against the time zone database that Phlo installs**, so that one that works on a laptop also works in a container.

## Consequences

- Projects that relied on London days have to set `timezone: Europe/London`. Partition keys are the same in every zone, and loaded data does not change. The day in which the zone changes should be loaded again.
- `timezone` cannot differ between schedules. Someone who needs that writes a schedule for their orchestrator.
- Backups keep to the clock of the computer, because that computer's own scheduler starts them.

## Alternatives considered

- **Ask during `phlo init`, or take the zone of the computer.** Rejected: a laptop and a server would then load different days from the same project.
- **A time zone on each decorator.** Rejected: a model that reads two loads would have no clear day of its own.
- **Keep days in one zone and schedules in UTC.** Rejected: a run just after midnight then loads the wrong day for part of the year.
