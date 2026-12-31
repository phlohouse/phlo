# ADR 0233: phlo keeps its own timetable, in the host helper

## Status

Accepted (2026-12-31). Amends [ADR 0099](0099-scheduled-online-backups-and-pitr.md): the entry in the machine's scheduler no longer makes the backups.

- Decision owner: phlo project maintainers
- Applies to the jobs that phlo does for itself, on every stack and orchestrator.

## Context

phlo has work of its own: looking for a newer version, making backups, tidying tables. Backups used the crontab of the machine, where nobody saw them. Tidying used the project's orchestrator, where it appeared among the user's loads and models. Nothing looked for a newer phlo unless someone opened the Upgrades page.

A puddle may have no orchestrator running, a lake has one, but not the same one in every project, and a backup stops the orchestrator. So the orchestrator cannot do all of this.

## Decision

1. **The host helper has a clock.** It already runs beside every project with the API, already starts and stops services, and already keeps a record of each job.
2. **A job that the clock starts is an ordinary job of the helper,** requested by `phlo`. It has the same log and the same steps as a job that a person requests, and it waits for its turn in the same way.
3. **The times are in `phlo.yaml`**: `backup.schedule`, and `upkeep:` for the rest. They are cron expressions in the project's `timezone`. The helper reads the file each time it checks, so a change needs no restart.
4. **A missed job runs only once.** Five minutes after the helper is running again, or the machine wakes up, the helper runs each missed job one time. A new schedule starts at its next time.
5. **Looking for updates is on by default, and everything else is off.** It installs nothing and sends nothing about the project.
6. **One page and one command list the jobs:** Upkeep and `phlo upkeep`. Home and the menu only show what needs someone's attention.
7. **The machine's scheduler only starts the helper,** when the machine starts.

## Consequences

- None of these jobs run while phlo is not running. `helper: false` turns all of them off. Users can still run `phlo backup run` from a scheduler of their own.
- Backup schedules now use the project's `timezone`, not the machine's time.
- On a machine made with `phlo host add`, the part that wakes the machine also keeps the times, and the helper leaves the backups to it.

## Alternatives considered

- **Use the orchestrator, and hide these runs.** Each orchestrator would need its own hiding, and a backup would stop the orchestrator that runs it.
- **A line in the crontab for each job.** Containers and Windows do not have one, and you only see its failures if you look for them.
- **A service of its own.** One more process for each project, which would need the same permissions as the helper.
