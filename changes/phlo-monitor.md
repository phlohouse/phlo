### Added
- phlo: add `phlo monitor`, a live terminal view of the lakehouse: services with CPU, memory, network and disk, assets and their freshness, pipelines with their runs and schedules, and the run journal, with events as they happen. Restart a service, materialize an asset, launch a pipeline, pause or resume its schedule, and cancel or retry a run, each after a confirmation that says what will happen. The screen ships for Linux, macOS and Windows in the new phlo-monitor package.

### Fixed
- phlo: a table receipt in the run journal no longer lists that table's asset as one of the run's assets.
- phlo: logs from a retried step are filed under the retry's run instead of the parent run.
- phlo-dagster: a failed `phlo materialize` shows the error itself instead of the orchestrator's traceback, and names a partition the asset does not have.
- phlo: a CPU spike event needs the CPU to stay high for three readings, so a single busy sample no longer raises one.
- phlo-api: a job whose owner is stored as JSON `null` no longer lists the owner "null".
- phlo-dagster: cancelling a run stops it. Steps run on threads now get the interrupt at once, and a step stuck in a call that does not return is failed as interrupted after 10 seconds, so the run ends as cancelled instead of staying "canceling" until the step finished.
- phlo-dagster: a cancelled run is recorded as cancelled in the run journal, not as failed; `phlo logs`, `phlo why` and `phlo monitor` say "cancelled", and a run that recorded no finished step says where it ended.
- phlo-dagster: jobs made with `define_asset_job` and schedules made with `build_schedule_from_partitioned_job` in workflow files are loaded; they were silently ignored.
- phlo: `phlo monitor` shows a service line that went quiet as one event, instead of a new one every time its "last seen" age changes.
