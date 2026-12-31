### Changed
- phlo: phlo now tidies tables and deletes old data itself while it is
  running. These jobs no longer appear among the runs of Dagster, Airflow or
  DBOS. `phlo upkeep` and the Upkeep page show when they run and how they
  went. `schedules.tidy` still sets the time for tidying, and the new
  `upkeep.old_data` sets the time for deleting old data. With `helper: false`,
  run `phlo storage tidy --all` and `phlo retention run` from a scheduler of
  your own
- phlo: `phlo services start` starts phlo's helper in every project, unless
  `helper: false` is set

### Added
- phlo: `phlo storage tidy --all` tidies every table
- phlo: a new alert, `upkeep_failed`, is sent when tidying tables or deleting
  old data did not work
- phlo-observatory: the Upkeep page now also shows tidying and deleting old
  data

### Fixed
- phlo: `phlo retention run --json` says which tables failed, and why
