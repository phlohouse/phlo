### Added
- phlo: add `phlo monitor`, a live terminal view of the lakehouse: services with CPU, memory, network and disk, assets and their freshness, pipelines with their runs and schedules, and the run journal, with events as they happen. Restart a service, materialize an asset, launch a pipeline, pause or resume its schedule, and cancel or retry a run, each after a confirmation that says what will happen. The screen ships for Linux, macOS and Windows in the new phlo-monitor package.

### Fixed
- phlo: a table receipt in the run journal no longer lists that table's asset as one of the run's assets.
- phlo: logs from a retried step are filed under the retry's run instead of the parent run.
- phlo-dagster: a failed `phlo materialize` shows the error itself instead of the orchestrator's traceback, and names a partition the asset does not have.
- phlo: a CPU spike event needs the CPU to stay high for three readings, so a single busy sample no longer raises one.
- phlo-api: a job whose owner is stored as JSON `null` no longer lists the owner "null".
