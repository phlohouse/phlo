### Added
- ci: nightly and on-demand crash recovery test on a live stack: kills the catalog, object store, query engine and orchestrator mid-ingest, mid-WAP write, mid-publish and while a run waits for approval, then checks for partial publishes, lost or duplicated rows and a clean resume (`scripts/benchmarks/crash_recovery.py`, docs/reference/crash-recovery.md)

### Fixed
- phlo-dlt: an ingestion staged as several files (DLT file rotation or several load packages) is written in one table commit; it was committed file by file, so a crash part-way through left part of the load published
- phlo-dagster: a WAP publication interrupted after recording its intent (code server or catalog killed) no longer stays at `merge_outcome_unknown` forever; the promotion sensor settles it from the catalog, publishing the audited candidate exactly once
- phlo-dagster: runs whose worker process died no longer show as running forever. Run monitoring fails launched runs the code server no longer executes (new `PhloRunLauncher` in the generated `dagster.yaml`), and `phlo materialize` runs record their process so a dead one is failed when the webserver restarts or the next `phlo materialize` starts

### Changed
- phlo-dlt: rows sharing a unique key in different staged files of one load are now handled like duplicates within one file (with Iceberg, the load fails unless `deduplication_order_by` says which row wins), instead of the arbitrary file order deciding
