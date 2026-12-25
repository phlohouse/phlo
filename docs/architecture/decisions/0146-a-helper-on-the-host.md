# ADR 0146: A helper on the host changes the services for a page

## Status

Accepted (2026-12-23). Amended by [ADR 0186](0186-say-when-the-computer-runs-short.md), which has the helper read the whole computer, and keep a reading every five minutes.

- Decision owner: Phlo project maintainers
- Applies to `phlo.hostjobs`, `phlo helper`, the `helper` setting in `phlo.yaml`, `/api/v1/host-jobs`, `/api/v1/host-services`, `/api/v1/alerts`, the `host` resource type, `phlo alerts on` and `phlo alerts off`, and Observatory's Services page.

## Context

Observatory is meant to be the one place to run a lakehouse from. It could show that a service was down, but the way to restart it was a command in a terminal on another computer. A service cannot do this itself. The API runs in a container and may be the thing that restarts, and an upgrade replaces it. A container that can control the others needs the Docker socket, and whoever has that socket controls the computer.

## Decision

1. **A small process on the host does the work.** `phlo services start` starts it when the project runs the API, and `phlo services stop` ends it. It runs as the person who started it. `helper: false` in `phlo.yaml` keeps it off. The pages then show the command to run instead.
2. **It runs only what is on a list.** Each entry of `phlo.hostjobs.kinds` names one phlo command and the details it accepts. There is no entry for a shell. A detail cannot start with a dash, so it cannot become an option.
3. **It opens no port.** The API writes a request in `.phlo/state/host-jobs`, and the helper looks there. It answers in `.phlo/host-jobs`, which the API's container can read and not write. Nothing in a container chooses a file for the host to write.
4. **It runs the command line, not a second version of it.** Every check, plan and undo of a command holds for the page too, and each page shows the command that does the same.
5. **Only administrators may ask.** A request needs `admin.manage` on the resource type `host`. The local identity of a project without sign-in has that grant, and no other `admin.manage` grant. Each request is in the audit log.
6. **Nothing waits for a helper that is not there.** The API refuses the request. Kept, it would run whenever the helper came back.
7. **A secret is in the request only until the helper takes it.** It goes to the command on standard input. The record, the list and the audit log do not have it.
8. **A job that changes the services runs alone and is finished.** Asked to leave, the helper completes the job at hand first. A job that was cut off by a crash is shown as interrupted and is not started again.
9. **How long a service is up and its memory are read only while someone looks.** The helper reads them every ten seconds, and stops 90 seconds after the last look.

## Consequences

- Someone who can act as an administrator in Observatory can restart services and turn alerts on or off. They cannot run any other command.
- A project made by an older release needs `phlo services init --force` once, so that its local identity may ask.
- Restarting the API or Observatory from the page makes the page lose sight of the job for a moment. The job goes on, and the page finds it again.
- Upgrades, backups and adding tools can become entries of the same list.

## Alternatives considered

- **Give the API the Docker socket.** Rejected: a fault in the API would then give away the computer. A stack without containers has no such socket either.
- **A web service on the host.** Rejected: it needs a port, a password and a certificate, and a container has to reach the host, which works differently on each system.
- **A container that does it.** Rejected: it could not upgrade phlo on the host, and it would need the socket too.
- **Let the operating system start it (systemd, launchd).** Rejected for now: it needs setup on each system. The helper comes back with `phlo services start`.
