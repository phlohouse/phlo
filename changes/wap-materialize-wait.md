### Added
- phlo-dagster: `phlo materialize --wait [--timeout SECONDS]` under WAP returns only once the run is published, blocked or failed, exits zero only when it was published, and reports the publication commit hash (or the failure reason code, such as `asset_checks_failed` or `approval_required`) in its output and `--json`. `phlo backfill --timeout` bounds each partition's wait.

### Fixed
- phlo-dagster: a WAP backfill stops waiting as soon as a partition's run is failed, cancelled or rejected instead of waiting until its timeout.
