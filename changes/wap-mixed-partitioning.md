### Changed
- phlo-dagster: a WAP launch can mix unpartitioned assets with assets that share one partitioning, as Dagster runs them without WAP. `phlo materialize --select`, `phlo backfill --select`, WAP cron schedules and watch sensors run seeds, daily marts and exports as one run published as one commit; the partitioned assets build the partition and the rest are rebuilt whole (in each partition's run for a backfill). Only two different partitionings in one selection are refused. Assets on one cron no longer split into a WAP schedule per partitioning.

### Fixed
- phlo: the WAP launch manifest seals the partition key and which assets build it. The worker and promotion refuse a run of another partition, and each asset step refuses a partition other than the one sealed for it.
- phlo-dagster: a WAP selection with partitioned assets and `--no-default-partition` is refused before a branch is created instead of launching without a partition.
- phlo-dagster: watch sensors build the latest partition of partitioned `with_assets` instead of requesting a run without a partition.
- phlo: a plugin cleanup failure during a registry clear is logged after the clear, so the log line can no longer re-enter the clear through the hook bus's first discovery.
