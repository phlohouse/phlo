### Added
- phlo: keep everything about one topic in one folder, `domains/<name>/`, with `ingest`, `transform`, `checks`, `metrics`, `reports` and `exports` in it. What is in the folder belongs to that domain (ADR 0223)
- phlo: add `phlo migrate domains`, which moves an older project to these folders and names. It shows the changes, and makes them with `--write`. `phlo upgrade apply` does the same for a project older than 0.21, and `phlo upgrade rollback` undoes it
- phlo-observatory: put a heading for each domain in the lists of data products, reports and metrics too

### Changed
- phlo: `phlo materialize` is now `phlo run`, `phlo workflow` is `phlo pipeline` and `phlo dataset` is `phlo products`, with no aliases for the old names
- phlo: the permissions on a table are `table.query` and so on, in place of `dataset.query`
- phlo: `PHLO_WORKFLOWS_PATH` is now `PHLO_DOMAINS_PATH`, and `phlo dev --workflows-path` is `phlo dev --domains-path`
- phlo: a run that `--json` describes has the reason `run_completed`, `run_failed`, `run_planned`, `run_submitted` or `run_published`
- phlo-api: `POST /api/v1/assets/{asset_id}/run` starts an asset, `/api/v1/authoring/pipelines` writes a pipeline, and `/api/v1/data-products/declared` lists what the project's code offers
- phlo-observatory: jobs are at `/jobs`, and the Datasets page is part of Data products
- phlo-dbt: the dbt project that `phlo init` makes is in `dbt/`

### Removed
- phlo: `phlo dataset migrate-overlay`, and the old file of dataset states that it read

### Fixed
- phlo: a project whose code is still in `workflows/` gets an error that says how to move it, where it would otherwise look empty
