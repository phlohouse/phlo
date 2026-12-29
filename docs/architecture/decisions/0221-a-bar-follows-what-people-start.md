# ADR 0221: A bar at the bottom of every page follows what people start

## Status

Accepted (2026-12-29).

- Decision owner: phlo project maintainers
- Applies to `phlo.hostjobs.steps`, `/api/v1/work`, `/api/v1/host-jobs`, and Observatory's bar and its page `/work/<id>`.
- Builds on [ADR 0146](0146-a-helper-on-the-host.md), whose helper runs the commands.

## Context

Each window that changed the lakehouse showed its own end: an upgrade, a restart, a tool, a backup, the update of a table. A window covers the page while it is open, and once it was closed nothing said how the change went. The helper on the host only kept the lines that a command printed, so a page could not say which step it was at, or how long it would take.

## Decision

1. **A window only asks.** It says what changes and what stays the same, and closes once the change has begun.
2. **One bar follows everything that people start.** `/api/v1/work` puts runs, loads of many days and requests to the host in one list. What a schedule starts is left out, because a large lakehouse would never be quiet otherwise.
3. **Each change has a page** with its steps, its services, its log and the other times it was done. What stops the whole lakehouse opens it by itself.
4. **A command notes its steps as it goes.** The helper gives the command a file, and `phlo.hostjobs.steps` writes named steps, the state of services and the size of downloads to it. Without that file it does nothing, so a command works the same in a terminal.
5. **The last time says how long it takes.** The steps of the last job of the same kind that worked give the coming steps and their usual times. phlo gives no share or time without that or a plan of the command itself.
6. **Only what can put itself right can be stopped**, and only until the command says that there is no way back.

## Consequences

- A new command that takes a while calls `steps.step("Copy the databases")` to be followed well. Without it, the bar shows only its name and its time.
- The names of steps are the same each time, since they are compared with those of the time before.
- While an upgrade or a restart takes the API away, the pages show what they knew last and say so.
- Which results someone has closed is kept in their browser, and not in the lakehouse.

## Alternatives considered

- **Keep a better window for each change.** Rejected: it still covers the page, and each kind of work would tell its story in its own way.
- **Only a page for each change, without the bar.** Rejected: nobody stays on it, and a table update is too small for one.
- **Read the steps from what a command prints.** Rejected: the wording changes, and Docker's own lines differ between versions.
