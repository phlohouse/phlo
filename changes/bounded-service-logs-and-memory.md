### Added
- phlo: rotate every service's container logs (10 MB x 3 by default) and give every bundled service a memory limit, so one service cannot fill the disk or exhaust the host's memory. Change or remove them in phlo.yaml with `infrastructure.logging`, `infrastructure.memory_limits` and `services.<name>.memory` / `services.<name>.logging`
