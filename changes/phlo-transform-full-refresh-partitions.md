### Added
- phlo-transform: full refresh of any transform asset (the `phlo/full_refresh_asset` run tag, `phlo transform run --full-refresh`) rebuilds the model from scratch instead of being refused
- phlo-transform: `@incremental partition=<column>` models with one date column are daily-partitioned assets whose runs rebuild only that day (`--partition-key`)
- phlo-transform: models build into ClickHouse when it is the project's query engine; ClickHouse now describes its session (`SessionQueryEngine`)
- phlo: `EngineSession.options` carries a dialect's other connection settings by name, so a tool opens any engine without knowing it

### Changed
- phlo-transform: the adapters and features phlo uses come from the installed engine's own report (`phlo-transform capabilities --json`), not a hard-coded list; an engine too old to report them is refused with reinstall guidance
