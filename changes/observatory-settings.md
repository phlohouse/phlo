### Added
- phlo-observatory: the Settings page has the settings of `phlo.yaml` that people change most, says what restarts before it saves, and can go back
- phlo: `phlo settings list` and `phlo settings set`, which restarts only what needs it and puts the old settings back when a service does not start
- phlo: a package lists what people can choose about its service in a `settings` block of `service.yaml` (ADR 0150)
- phlo-dagster: `PHLO_DAGSTER_MAX_RUNS` sets how many runs go at once
- phlo: `api.second_factor` asks for a second sign-in step before the most careful changes

### Changed
- phlo: giving someone a role, making a token, merging a branch, going back to an older table and loading one in full no longer need a second sign-in step, unless `api.second_factor` or regulated mode asks for one

### Fixed
- phlo-observatory: saving late tables, alerts, tidying and the pages in the menu works. The API refused it every time
- phlo: the admin of a lakehouse without sign-in may save settings and change who has access. Existing projects get this with `phlo services init --force`
- phlo: on a project without containers, a worker that stops right after it starts no longer counts as started
- phlo: `phlo secrets set` refuses a name that decides how programs run, such as `PATH`, also without `--apply`
- phlo: `phlo secrets rotate` does not start on a secret when the service that has to check the new value is stopped
- phlo: a service that reads a secret through one of your own Compose files restarts when the secret changes
- phlo: a role in `roles.yaml` may include a built-in role that the file does not list
- phlo-api: People and access offers a change only to someone who may make all of them
