### Changed
- phlo-dagster: a run's steps now run on threads instead of one worker process per step, so the definitions load once per process rather than once per step. On Linux, when many steps are ready at once they are split into batches over the run's process and up to one warm worker process per CPU. macOS hosts, which ran every step one at a time, now run them on threads of the run's process. On the scale envelope at 0.25 (fresh lakehouse, 4 vCPU), 25 small ingestion assets fell from 28.8 s to 13.1 s and the Python CPU the whole pipeline used from 70 s to about 31 s. `PHLO_FORCE_IN_PROCESS_EXECUTOR` and `PHLO_FORCE_MULTIPROCESS_EXECUTOR` keep the old behaviours
- phlo-dbt: generated dbt profiles use 8 threads instead of 2 (`DBT_QUERY_THREADS`); dbt's threads mostly wait on the query engine
- phlo-dlt: staged rows get their `_phlo_row_id` ULIDs from one vectorised call instead of a Python object per row (250k rows: 0.7 s to 0.08 s)
- phlo-iceberg: a merge skips its per-key delete when the table's file bounds show no file can hold an incoming key, as on a first load or a new day's keys (a 250k-row merge into a new partition: 6 s to 2.2 s)
- phlo: capability discovery is reused while the installed plugins, environment and project configuration are unchanged, so the steps of one run share one discovery

### Fixed
- phlo-iceberg: pyiceberg's shared worker pool could deadlock when several tables committed at once in one process; nested pool work now runs in the submitting worker
