# ADR 0188: A project without containers can run one tool in a container

## Status

Accepted (2026-12-25). Amends [ADR 0141](0141-services-without-containers.md) and [ADR 0149](0149-tools-describe-themselves.md).

- Decision owner: Phlo project maintainers
- Applies to `infrastructure.container_backend: none`, `phlo services`, the Tools page and what works on running services: backups, restores, new passwords, storage and the monitor.

## Context

A puddle runs its services as processes, so it needs no Docker. Every tool on the Tools page only runs in a container, so a puddle refused all of them and told people to move to a bigger stack. Someone who only wanted notebooks had to put the whole lakehouse in Docker, or do without.

The choice was all or nothing because Phlo asked one question, "does this project use containers?", and used the answer for every service.

## Decision

1. **Each service answers for itself.** One with a `dev.command` is a process. A tool without one runs in a container beside the processes, when someone adds it.
2. **The setting stays as it is.** `container_backend: none` still says that the project's own services need no containers. Adding a tool is the choice to use one for that tool, so there is no second switch.
3. **`.phlo/docker-compose.yml` is there only for the tools.** It has the tool, its helpers and nothing else, and it goes with the last tool. While it is not there, Phlo does not look for Docker or Podman.
4. **A process has a way for containers, which it declares.** `dev.for_containers` in the manifest is a small container with the service's name on the tools' network, which passes connections on. PostgreSQL's one is a proxy to a socket in `.phlo`, or to the computer's own port where containers run in a virtual machine. PostgreSQL still listens on loopback only, and still asks for the password.
5. **A process gets a tool's published port.** Manifests give addresses as containers see them. Phlo puts `127.0.0.1` and the port of this computer in their place.
6. **No container engine means no change.** Adding a tool looks for one before it installs or writes anything, and says what is missing. With `--no-start` nothing has to run yet, so only the later start looks for one.
7. **A tool says itself why it is no use here.** `tool.no_use_without_containers`, or `tool.no_use_without_needs` for a provider that the lakehouse does not have, is a sentence that the Tools page shows. So Phlo has no list of tools that work.
8. **Everything that works on services covers both.** Stop, start, status, logs, ports, backup, restore, new passwords, storage and the monitor take processes and tools together. So does the check of [ADR 0187](0187-hand-out-a-shell-or-a-password-only-at-the-computer.md): a tool that other computers can reach counts.

## Consequences

- On a puddle, notebooks, ClickHouse, ClickStack, Kafka, pgweb, PostgREST and the observer work. Superset, Hasura, the catalogue, OpenMetadata, Traefik, Prometheus, Loki, Alloy and Grafana do not, and each says why.
- Two of those, Hasura and the catalogue, only lack an extension that the PostgreSQL package from PyPI comes without. They work here once it has them.
- If Docker is off, the puddle still starts and works. Only the tool does not.
- A backup of a puddle with such a tool also has its volumes, so making and restoring it needs Docker.
- Automated tests start real containers for this on Linux only.

## Alternatives considered

- **Put all services in containers when the first tool is added.** Rejected: that is a move to another stack, with tables and records to carry over.
- **Run the notebook kernels as processes.** Rejected: a kernel runs any code. Its container keeps it from the project's files, passwords and network.
- **Let PostgreSQL listen on all addresses.** Rejected: other computers could then reach it.
- **Use the host's network for the tools.** Rejected: it works differently in Docker Desktop and Podman, and a tool would reach every program of this computer.
