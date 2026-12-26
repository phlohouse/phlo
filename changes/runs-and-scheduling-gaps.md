### Added
- phlo: `phlo wap settle RUN_ID --published` or `--not-published` says how a
  held run ended when phlo cannot tell (`merge_outcome_unknown`,
  `independent_gold_review_required`). The next promotion check finishes the
  run, or publishes it again through its checks and approval
- phlo-dbos: `phlo status` shows how fresh each table is, and has `--stale`
- phlo-dbos, phlo-airflow: the first number of `freshness_hours` sends a
  warning, as it does on Dagster
- phlo: an orchestrator can tell which runs were killed (`InterruptedRuns`)

### Changed
- phlo-dagster: `phlo status --stale` goes by each asset's `freshness_hours` or
  `cron`, not by a fixed 24 hours. A table with neither is never too old
- phlo: `phlo backfill --timeout` is refused on Dagster and DBOS without
  write-audit-publish, where it did nothing
- phlo: `PartitionSpec` refuses a `kind` other than `daily`, which every
  orchestrator ran as an asset without partitions
- phlo-dlt: a new workflow gets `freshness_hours=(26, 48)`, which does not warn
  every day for a table that is loaded once a day

### Fixed
- phlo-dbos: the alert for a failed asset is sent when it fails, not when the
  whole run ends
- phlo-dbos, phlo-airflow: a `watch` that never answers is given up after five
  minutes, reported once and tried again later. On DBOS it stopped that watch
  for good, without a word
- phlo-dagster, phlo-dbos, phlo-airflow: tables without partitions that a missed
  day reads are loaded before that day, not after it
- phlo-dbos: after the process of a run is killed, `phlo logs`, `phlo why` and
  `phlo monitor` say that it was interrupted and how to carry on, not that it
  is running
