### Added
- Nightly WAP matrix (`.github/workflows/wap-matrix.yml`, `scripts/benchmarks/wap_matrix.py`): every Write-Audit-Publish path (manual, mixed dlt/dbt/seed/export selections, incremental dbt, failing checks, retries, approval, overlapping runs, cron, watch, backfill) on a fresh lakehouse, on Dagster, Airflow and Dagster with TLS.

### Fixed
- phlo-dbt: dbt sources that name the lakehouse catalog (`database: iceberg`) read the WAP run's branch instead of the published target; WAP runs always load the seeds they select.
- phlo: exports built in a WAP run become current and are delivered only once the run is published; `phlo.helpers.io` readers read the run's ref.
- phlo: the first scheduled or watched runs on a new lakehouse no longer block each other with `target_hash_drift` (the empty target gets a first commit before branching).
- phlo: a step retried inside a WAP run no longer fails evidence recording, and its run no longer stays `promotion_pending` (`'retrying' is not a valid RunStatus`); reconciliation that keeps failing settles after five ticks.
- phlo-dagster: a watch or cron launch and the queued-launch sensor can no longer launch the same run twice; the queued-launch sensor no longer crashes on a waiting `phlo materialize`; failed, cancelled and aborted runs report `dagster_run_failed`, `dagster_run_canceled` and `dagster_run_aborted`.
- phlo-dlt: an unpartitioned source function no longer needs a `partition_date` argument.
- phlo-airflow: a group DAG (a dbt project) builds only the selected assets, and a WAP task refuses assets its launch did not seal.
- phlo-transform: WAP runs say why models failed; `phlo materialize` under WAP no longer needs the transform engine on the host.
- phlo: phlo errors are shown without a traceback; WAP on a catalog without branches names the catalog and the fix.
- phlo: inside a container, a service name that does not resolve (the service is restarting) is no longer rewritten to `localhost`; a code server or daemon started while Trino restarted kept pointing at itself, and WAP refused every promotion as configuration drift.
