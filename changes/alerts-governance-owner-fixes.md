### Changed
- phlo: `phlo governance check` prints how many tables it checked, says when no pipeline declares anything, and reports `tables_checked` in `--json`

### Fixed
- phlo-dagster: a table later than its `freshness_hours` sends an alert on Dagster, once each time it becomes late
- phlo: `phlo governance check`, `phlo governance export` and the `phlo products` commands read the project's own pipelines, instead of passing or listing nothing unless each module was named
- phlo-transform: a model's `-- @owner` is recorded on its asset
