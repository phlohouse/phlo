# ADR 0180: A project without containers starts and backs up by itself

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Applies to `phlo backup`, `phlo restore` and `phlo services boot` in projects without containers.

## Context

A puddle has no Docker, and `phlo backup create` refused to run on one. The course had people write a backup script and a systemd unit. A container engine starts its containers after a reboot, and nothing did that for a puddle's services.

## Decision

1. **`phlo backup` works on a project without containers.** Its tables, databases, secrets and record of runs are files, so the set has one part: those files. The commands, the format and the checks are the same as for a stack in containers.
2. **Services stop and runs wait while the files are read.** A backup is then one moment in time. It waits for runs that are going, and holds off new ones. The services that ran before run again afterwards, also when the backup fails.
3. **What can be made again stays out:** downloads, logs and caches. A folder is a cache when it holds a `CACHEDIR.TAG`, so a package marks its own.
4. **`phlo services boot enable` starts the services with the machine.** It uses the user's own crontab, or Task Scheduler on Windows, as the backup schedule does. It needs no administrator.
5. **Backups that need no pause, and recovery to a point in time, are refused** with the reason. They depend on a database server that keeps a log of changes.

## Consequences

- The nightly backup pauses a puddle's services for as long as the copy takes.
- `@reboot` runs when the machine starts, also when nobody signs in. A crontab entry needs the cron service, which small server images can lack. The command says so.

## Alternatives considered

- **Write a systemd unit.** Rejected: it needs `sudo`, or a setting that lets a user's services run without a session, and does not work on macOS.
- **Copy the files while runs go on.** Rejected: the catalogue and the data files could then be from two moments.
