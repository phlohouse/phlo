### Changed
- phlo-transform is part of blessed core next to dbt (dbt stays the `phlo init` default), covered by the release gates and the transform-stack golden path, which now also builds a daily-partitioned model and restores a backup (ADR 0126)
- The WAP run-evidence profile fills its transform stage from the project's transformation provider, and only the root contributions and their dependencies add requirements, so an installed but unused engine no longer demands evidence

### Added
- phlo-transform runs emit `transform.start`/`transform.end` (with built relations) and `lineage.edges` events, like dbt, and contribute `phlo-transform.transform` run evidence
- Image build contributions can declare `state_paths`; `phlo services init` records them as the `phlo.backup.state` label and `phlo backup` keeps them

- The Observatory workflow wizard offers a Phlo Transform model as a transform stage; wizard contributions can supply their own `scaffold`

### Fixed
- `phlo restore` no longer leaves phlo-transform's state newer than the restored tables, which made the engine skip models as up to date
