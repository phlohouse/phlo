### Changed
- phlo-transform is part of blessed core next to dbt (dbt stays the `phlo init` default), covered by the release gates and the transform-stack golden path, which now also builds a daily-partitioned model and restores a backup (ADR 0126)
- The WAP run-evidence profile fills its transform stage from the project's transformation provider, and only the root contributions and their dependencies add requirements, so an installed but unused engine no longer demands evidence

### Added
- phlo-transform runs emit `transform.start`/`transform.end` (with built relations) and `lineage.edges` events, like dbt, and contribute `phlo-transform.transform` run evidence
- Packages can name state they keep inside the project with a `phlo.project_state` entry point; `phlo services init` records it as the `phlo.backup.state` label and `phlo backup` keeps it

- The Observatory pipeline wizard offers a phlo-transform model as a transform stage; wizard contributions can supply their own `scaffold`

### Fixed
- `phlo backup` of a DuckLake project now includes the lakehouse's catalogue and data files (`.phlo/ducklake`); before, a backup held no table data
- `phlo restore` no longer leaves phlo-transform's state newer than the restored tables, which made the engine skip models as up to date
- phlo-dbt: services that start together on one project (Dagster code server, phlo-api) no longer run `dbt parse` at once; one parses while the others wait and reuse its manifest, so startup no longer fails intermittently with `manifest_unavailable`
