# ADR 0096: Bounded service logs and memory

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers

## Context

Docker keeps container logs without limit and lets a container use all of the host's memory unless told otherwise. A Phlo stack runs on one host, so one chatty or leaking service could fill the disk or starve every other service. Only four of the 54 bundled service definitions set a memory limit and none limited its logs.

## Decision

1. **Log rotation is a stack default.** The Compose generator gives every service, bundled, third-party or inline, the same log rotation: 10 MB files, three kept. The selected container backend renders it (`compose_logging`): Docker uses `json-file` with `max-size` and `max-file`; Podman, which keeps no rotated files, caps its `k8s-file` log at `max-size`. A service's own `compose.logging` is left alone.
2. **Memory limits are package data.** Each service definition declares `compose.mem_limit`, sized from measured peak use on the default stack and the scale envelope workload, with headroom. Core reads no service names: the limit travels with the package. A test keeps every bundled definition declaring one.
3. **The project decides.** `infrastructure.logging` (a rotation policy, or `false` to leave the engine's logging untouched) and `infrastructure.memory_limits: false` change the whole stack. `services.<name>.memory` (a size or `unlimited`) and `services.<name>.logging` change one service and win over the stack-wide switches. Invalid values fail `phlo services init`.

## Consequences

- A service that outgrows its limit is killed by the kernel and restarted by its restart policy; the fix is a larger `services.<name>.memory`. The reference documents how to spot `OOMKilled`.
- Workloads run in `dagster-code`, so its limit is the one most projects will tune.
- Plugin authors declare `compose.mem_limit` for each container they add (write-a-plugin guide).
