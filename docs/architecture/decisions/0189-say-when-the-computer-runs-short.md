# ADR 0189: Say when the lakehouse's computer runs short

## Status

Accepted (2026-12-25). Amends point 9 of [ADR 0146](0146-a-helper-on-the-host.md).

- Decision owner: Phlo project maintainers
- Applies to `phlo.hostjobs`, `phlo.alerts`, `/api/v1/host-health`, Observatory's System health page, and the disk on its Storage page.

## Context

Observatory showed the memory and processor of each service, and nothing about the computer as a whole. A lakehouse that runs out of memory or disk stops in ways that look like something else: the system ends a query engine, or a load fails halfway.

There can be two machines. Docker on a Mac runs in a virtual machine with its own memory and disk, and that is the one that usually fills up first. The API cannot tell either of them: in a container it sees the containers' machine, and without containers it sees the computer.

## Decision

1. **The helper on the host reads the computer**, because only it always runs there. It uses `psutil`, which reads Linux, macOS and Windows the same way.
2. **A running container of the project tells about the containers' machine.** The helper asks it for `/proc` and `df`, which works for every container tool and needs no container of its own.
3. **The boot ID of the kernel says whether there are two machines.** The same ID means the containers share the computer, and it is shown once. This needs no knowledge of Docker Desktop, Colima or Podman.
4. **What cannot be read is "Not known".** If no container can answer, the page says how large the containers' machine is, and not how full.
5. **Phlo decides when little is left, in one place.** It takes a share and an amount, because a tenth of a large disk is still plenty. Pages, the menu, Storage and alerts all use that answer.
6. **A busy processor is no emergency.** It is marked after half an hour, on the page only.
7. **The helper reads every five minutes even if nobody looks.** Without that there would be no history and no warning. It still reads every ten seconds while someone looks.
8. **Alerts read what the helper wrote.** The orchestrator that sends them often runs in a container, where it would see the wrong machine. An answer older than 15 minutes counts as none.

## Consequences

- Without the helper (`helper: false`) there are no numbers and no such alerts.
- `psutil` is a dependency of phlo. Only the helper loads it.
- If the computer itself stops, nothing here says so. A heartbeat outside it does.

## Alternatives considered

- **Read `/proc` in the API.** Rejected: on a Mac that is the virtual machine, and nothing would say so.
- **Ask Docker how much memory it has.** It says how large the machine is and not how full. It is used only when no container can answer.
- **Add Prometheus and its node exporter.** Rejected: two more services, for a project that wants one page. ClickStack is there for people who want more.
- **Let people set the limits.** Left out until somebody needs it.
