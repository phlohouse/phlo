# ADR 0131: Squash build history and label writes with their logical date

## Status

Accepted (2026-12-18).

- Decision owner: Phlo project maintainers
- Applies to table stores whose history is lake-wide; DuckLake is the first ([ADR 0089](0089-local-stack-ducklake-duckdb.md)).

## Context

DuckLake keeps one snapshot history for the whole lake and commits a snapshot for every statement. A dbt build of a hundred models therefore leaves a hundred or more snapshots, each a half-built state of the lake that nobody wants to travel back to, and a rebuild leaves the files of every replaced table behind until those snapshots expire. Separately, a backfill commits today: DuckLake's `AT (TIMESTAMP => ...)` follows the wall-clock commit time, not the logical date of the partition a write loaded, so time travel by date does not work for backfilled or replayed data (issue #1624).

## Decision

1. **A capability, not a store check.** `phlo.capabilities.BuildSnapshotStore` has `build_snapshot_marker()` and `squash_build_snapshots(marker, schemas=...)`. phlo-dbt takes a marker before a build and, when the build succeeds, asks the selected table store to squash; it never names DuckLake. A store without the capability is left alone.
2. **Only the build's own churn goes.** dbt's commits carry no label (DuckDB has no per-connection commit message), so a snapshot after the marker counts as the build's when every object it changed lives in a schema the build wrote (the schemas of the models, seeds and snapshots in `run_results.json`) and it carries no commit message. The build's last such snapshot is the state it left and stays; the ones before it are expired. The state before the build, writes by other runs and labelled commits stay, and so does a labelled commit that lands after the build but before the squash. Files only the expired snapshots referenced are deleted (`ducklake_cleanup_old_files`).
   - **Builds are registered, so overlapping builds are left alone.** The marker records the build in a `phlo_build_runs` table in the catalogue database (beside DuckLake's tables, not a lake table, so no snapshot), and every build reports its end, failed or not. A build whose window overlapped another build's expires nothing, since their unlabelled snapshots cannot be told apart; a failed build expires nothing. A build that never reported its end stops counting after 24 hours; a finished build is kept while any build that overlapped it is still running or finished within the last 24 hours.
   - **Upkeep never blocks a build.** Failing to take the marker skips squashing for that build; failing to squash is logged and reported in the transform metadata.
3. **On by default, with an opt-out.** The intermediate states are never a meaningful point in time, so squashing is the default; `DBT_KEEP_BUILD_SNAPSHOTS=true` keeps them. A squash failure after a successful build is logged and reported in the transform metadata, not raised.
4. **Writes carry their asset run.** `phlo.capabilities.write_scope.table_write_scope` is set by the shared `run_asset_function` and `run_group_function` (which names the asset only when a group runs one), so the Dagster and Airflow adapters both make the asset key, partition key and run id of the asset being run known to the table writes inside it, without widening every write method. DuckLake commits each of its writes (create, append, merge, overwrite, delete, rollback, import, retention) with author `phlo`, a short message and `commit_extra_info` JSON holding them, and `list_snapshots` reports them.
5. **Logical-date lookup lives in the lake.** DuckLake creates `main.snapshot_for_date(d, table_name := NULL)` once (a persisted macro, `CREATE MACRO IF NOT EXISTS` in the write transaction, so no extra snapshot): the newest Phlo-labelled snapshot whose partition is on or before `d`. DuckDB's `AT` clause takes no subquery, so it is used through a variable.

## Consequences

- A dbt build leaves two snapshots instead of one per statement, and rebuilds no longer keep replaced tables' files.
- Labelling uses DuckLake's own commit message columns, so no index table and no extra snapshot per write.
- `snapshot_for_date` assumes partitions were loaded in date order, which a backfill does; an out-of-order load has no single snapshot that is "the table as of" a date.
- Other stores can adopt either part: Iceberg could record the same scope in snapshot summary properties.

## Alternatives considered

- **An `_ingest_runs` index table.** Each index row is a second write and a second snapshot per load, and the snapshot id is only known after commit; commit labels need neither.
- **Expire everything between the marker and the end.** Simpler, but it would also expire an ingestion run's snapshot that landed during the build.
