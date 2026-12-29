### Added
- phlo: add `phlo try run MODEL`, which builds a changed model and everything downstream on a
  private copy of the lakehouse and shows the rows and columns that differ from the live tables.
  `phlo try list`, `inspect` and `discard` manage the tries, which are kept for 7 days
- phlo: add the `LakeCopyStore`, `RelationColumnsEngine` and `PrivateRunOrchestrator` capabilities,
  the `phlo/private_run` asset tag, and `private_runs` on `HookRegistration`, so a table store, query
  engine, orchestrator or transform package can take part in a try without core knowing it
- phlo-ducklake: make private copies of the lakehouse, with a SQLite or Postgres catalogue. Clean-up keeps
  the data files an open copy reads

### Changed
- phlo: list a run on a private copy in `phlo logs --runs` with a mark, and leave it out of the
  history that `phlo logs` and `phlo why` judge live runs by

### Fixed
- phlo-dbt: give a run on a branch its own `profiles.yml`, so it cannot redirect a live build that
  starts at the same moment, and refuse it when the project's profile is for another engine
- phlo-api: a notebook schedule set in the very second one of its slots begins waits for the next slot
  instead of running at once
