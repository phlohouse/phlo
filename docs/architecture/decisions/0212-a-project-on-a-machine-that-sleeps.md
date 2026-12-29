# ADR 0212: A project can run on a machine that sleeps between its loads

## Status

Accepted (2026-12-28).

- Decision owner: phlo project maintainers
- Applies to `phlo host`, `phlo deploy`, `phlo.hosting`, the `project_host` capability, phlo-core-plugins and phlo-dbos.

## Context

A puddle runs on somebody's own computer, and its schedules stop when that computer sleeps. The way out was a rented server that is always on, which its owner has to install, update and lock down. Most puddles load for some minutes a day, so nearly all of what the server costs is for waiting.

Fly.io starts and stops small machines through an API, bills them by the second, and keeps their disk. It does not start one at a given minute: a machine with a schedule starts "hourly" or "daily", at a time that Fly.io picks. A sleeping machine also cannot wake itself.

Observatory on a puddle has no sign-in, because only the computer it runs on can open it.

## Decision

1. **Who runs the machine is a capability.** A `ProjectHost` makes, wakes, changes and deletes a machine, and says how to run a command on it. `phlo host add PROVIDER` picks one by name. Everything else in phlo asks the capability. The first one is Fly.io, in phlo-core-plugins, so a new project has it.
2. **An orchestrator says when it is needed next.** `SleepingOrchestrator` has `activity` (what runs or is about to) and `wake_times`. phlo-dbos has it. A project whose orchestrator or services do not fit is refused before anything is made.
3. **The project decides when to sleep, not the provider.** One process on the machine, the keeper, starts the services, makes the backup that is due, and looks for loads, backups, deploys and commands from outside. After two quiet minutes it holds new runs as a deploy does, tells the host when to wake, stops the services and ends. If the host could not be told, it stays awake: that costs a little, and a machine that never wakes loads nothing.
4. **A second, very small machine wakes the first.** Fly.io starts it every hour. It reads the time that the keeper wrote, waits when that is within 90 minutes, and starts the project. For a wake that is sooner than the hourly start can be counted on, the keeper makes one that runs once and deletes itself.
5. **The machine has no public address.** `phlo host open` and `phlo host run` go through flyctl's own tunnel, with the owner's sign-in at Fly.io. Other people come through a private network ([ADR 0213](0213-share-a-machine-that-sleeps.md)). The machine holds a token that can only change its own app, and only the keeper sees it.
6. **`phlo deploy` keeps its meaning.** With a `host:` in `phlo.yaml` it sends the commit and runs `phlo deploy` on the machine. The first version is installed and checked there before anything starts.
7. **phlo makes no choice that costs money by itself.** It shows the price and asks first. The account is the owner's.

## Consequences

- A project costs cents for the hours it works, and the guide says how many. Prices are written in the code with their month, and need care.
- A source that is watched is only looked at while the machine is awake. `host.wake` adds times for that.
- Everything outside the project's folder and the home folder is new after each sleep.
- The machine's disk is one disk. phlo says so after each deploy until backups go to a bucket.
- Tests run against a stand-in for Fly.io in `phlo_testing.fly_stand_in`, which can also run the machines as real containers. The real Fly.io needs an account, so no test in CI uses it.

## Alternatives considered

- **Let Fly.io's proxy start and stop the machine.** Rejected: it does so for web requests, so it needs a public address, and it would stop a machine in the middle of a load that nobody watches.
- **Give the project's own machine a schedule.** Rejected: the start is at a time that Fly.io picks, and such a machine cannot be started by hand.
- **Keep a waker running all the time.** Rejected: it costs about as much as the project itself.
- **Wake it from GitHub Actions.** Rejected: it needs a repository there and a secret outside the project, and its schedules can be late by an hour or be left out.
- **A server that is always on.** Still there: [Put it on a server](../../learn/put-it-on-a-server.md). It fits a project that several people use all day.
