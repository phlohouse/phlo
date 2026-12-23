# ADR 0141: Services of a puddle run without containers

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to `infrastructure.container_backend`, the `phlo services` commands, `phlo secrets rotate`, `phlo migrate stack`, and the `dev` section of service manifests.
- Builds on [ADR 0140](0140-puddle-pond-and-lake.md) (stacks) and [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) (DBOS without services).

## Context

A puddle needs no Docker, so it had no Observatory: the web UI, its API and the PostgreSQL the API keeps incidents and settings in only came as containers. Someone working alone still wants to see their assets, launch a run and query a table. The parts were nearly there. Service manifests already had a `dev` section with a command to run on the host, but `phlo services start --native` still needed a generated Compose file, a container runtime for the rest, and Node.js and web sources that a published package does not carry.

## Decision

1. **`container_backend: none` is a third way to run services.** With it, every `phlo services` command works on processes: `add`, `start`, `stop`, `restart`, `status`, `logs`, `list`, `ports` and `remove`. No Compose file is written and no container runtime is looked for. `phlo init` writes it for a stack whose data and orchestrator are both on this machine, and a move to another stack takes it out.
2. **Nothing runs unless it is enabled.** A puddle starts with no service. `phlo services add observatory` installs, configures and starts it with what it needs. A service's needs are what its `dev.depends_on` names, and for a service that shows or starts runs, the service that runs the assets.
3. **A manifest says how its service runs here, and core names none.** `dev.command`, `dev.health_check` (`http://` or `tcp://`) and `dev.packages`, the extras that bring the program, are enough for any package to take part. A service without a `dev.command` is refused with the setting that would allow it.
4. **The programs come from PyPI.** PostgreSQL and Node.js are in the `native` extras of `phlo-postgres` and `phlo-observatory`, so an ordinary install does not grow. The released `phlo-observatory` wheel carries the built web server.
5. **The API keeps PostgreSQL.** It has one schema, one set of migrations and one kind of locking on every stack. The major version is the container image's.
6. **A credential that a service sets in its own data when it starts only needs a restart.** `dev.sets_at_start` names it. PostgreSQL applies its password before it listens, so rotation needs no second way in.
7. **Processes listen on loopback only**, PostgreSQL asks for the generated password, and the web server gets none of the project's credentials.

## Consequences

- Observatory works on a machine where Docker is not allowed or not wanted.
- Processes have no memory limits and no restart policy, and do not come back after a reboot.
- Incidents, query history and settings are in `.phlo/postgres` on a puddle and in a volume elsewhere, and a move does not carry them.
- PostgreSQL refuses to run as root, so under root phlo runs it as the owner of the project folder or as `nobody`. A project below root's own home folder cannot do that and is refused.
- Image builds use `.phlo` as their context, so its data, credentials and records are now left out of it.

## Alternatives considered

- **SQLite for the API's records.** Rejected: a second dialect for every migration and query, for the sake of one process.
- **One process that serves everything.** Rejected: the web server is a Node.js program, and a crash of one part would take the others along.
- **Observatory on by default on a puddle.** Rejected: a puddle has nothing to start, and that is why people pick it.
