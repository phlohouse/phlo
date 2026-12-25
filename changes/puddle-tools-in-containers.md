### Added
- phlo: a puddle can add a tool that only runs in a container, such as notebooks. Only that tool needs Docker
  or Podman, and everything else keeps running without. `phlo services`, backups, restores, new passwords,
  storage and the monitor include it (ADR 0188)
- phlo: a tool says with `no_use_without_containers` in its `tool` block why it does not work on a puddle, and
  `phlo services tools` and the Tools page show it
- phlo: a service that runs as a process says with `dev.for_containers` how a tool in a container reaches it

### Changed
- phlo-observatory: on a puddle, the Tools page offers the tools that work there, and says what each needs

### Fixed
- phlo: restoring a backup of a puddle no longer replaces the lock of the running helper, which left several
  helpers running and the pages for changes waiting
- phlo-postgres: a puddle's PostgreSQL starts again after a backup was restored as root
- phlo-api: a notebook whose Python cannot start says why, instead of "Internal Server Error"
