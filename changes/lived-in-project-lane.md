### Added
- ci: a nightly lived-in project lane (`scripts/lived_in_project.py`) installs
  phlo and every package from wheels, runs a hardened (`--secure`) stack as the
  host user, edits phlo.yaml, the dbt profile, the access policies and a
  generated file by hand, then re-runs `services init`, `add`, `remove`,
  `init --force` and `upgrade plan`. It fails if anything the user wrote is
  lost, any project path changes owner, a generated secret leaks into
  container configuration or logs, or the hardening is not really on
