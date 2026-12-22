### Changed
- phlo: `phlo metrics` reads the project's run journal, so it works on every orchestrator with no service running. The JSON and exported fields are renamed to match (`runs_ok`, `rows_written`, `p95_duration_seconds` and so on); a number nothing recorded is `null`, never zero
- phlo: `phlo metrics export --format prometheus` exports the run summary along with the maintenance metrics

### Removed
- phlo: `phlo.metrics.MetricsCollector` and its Postgres, Nessie, Prometheus and query engine settings (`METRICS_QUERY_ENGINE`, `METRICS_QUERY_CATALOG`)

### Fixed
- phlo: `phlo metrics summary` printed zeros for every number on a working stack, and `phlo metrics asset` printed 0 rows for every run. A project with no runs, an unknown asset and an unreadable `--period` are now said as such
- phlo-dagster, phlo-airflow: runs record how many rows a load wrote (`rows_inserted` was not read), so run records and the observer show them
- phlo-airbyte: a sync's row count is recorded in the run
- phlo-iceberg, phlo-ducklake: each write records its size and the size of the table after it; DuckLake writes now appear as commits in `phlo logs --run`
- phlo-airflow: each asset of a grouped build (a dbt project) records its own result and duration in the run, so one failed model no longer reads as every model failing
- phlo: `phlo why <asset>` explains a failed asset of a grouped Airflow build instead of saying it did not run, and `phlo logs --run` lists each asset of the build as a step
