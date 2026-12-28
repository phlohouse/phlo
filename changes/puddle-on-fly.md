### Added
- phlo: `phlo host add fly` gives a project without containers a small machine
  at Fly.io that sleeps when nothing runs and wakes for each scheduled load and
  backup. `phlo deploy` then puts versions live there. `phlo host open` opens
  its Observatory on your own computer, and nothing of it is on the internet.
  `phlo host` also has `run`, `status`, `secrets`, `bring-tables`, `resize` and
  `remove`
- phlo: other providers can be added with the `project_host` capability, and
  other orchestrators with `SleepingOrchestrator`
- phlo-core-plugins: the Fly.io provider
- phlo-dbos: says when its next run is due, so that a machine can sleep until then
### Changed
- phlo: in a project without containers, `phlo deploy` also puts a version live
  that has another release of phlo, after a backup. It does not go back over
  such a change: restore that backup instead
### Fixed
- phlo: `phlo deploy` puts a version with encrypted secrets live over one whose
  secrets are readable, and back
- phlo: a backup of a project without containers leaves out how that computer
  shares Observatory, so restoring it on another computer locks nobody out
