### Fixed

- WAP runs no longer fail on dbt (and phlo-transform) models materialised as views. A run's Trino catalogue is now the main Iceberg REST catalogue pointed at the run's branch (`iceberg.rest-catalog.prefix`), instead of Trino's `nessie` catalogue type, which cannot create views (issue 1610).
- A WAP run that fails, is cancelled, fails its checks or is rejected drops its Trino query catalogue when it ends; its branch is still kept for audit until retention cleans it up.
- `phlo logs --runs` no longer lists entries that stay "running" forever: ids that only correlate events (WAP batches and logical runs, sensor ticks, Airflow's housekeeping DAG runs) are not listed as runs.
- A failed or cancelled WAP run on Airflow is reported as `airflow_run_failed` / `airflow_run_cancelled`, not `dagster_run_...`.

### Added

- `phlo wap discard RUN_ID` deletes an ended, unpublished WAP run's staging branch and query catalogue on the promotion sensor's next tick, instead of waiting for retention.
