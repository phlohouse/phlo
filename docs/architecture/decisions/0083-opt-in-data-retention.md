# ADR 0083: Opt-in data retention enforced through a declared table-store capability

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers
- Builds on ADR 0077 (per-source policies as decorator arguments) and the maintenance contracts of ADR 0049.

## Context

A lakehouse table grows forever unless someone deletes from it, and deleting rows from an Iceberg table does not remove them: earlier snapshots still reference the old data files, so the rows stay readable by time travel and stay in object storage. Phlo is a framework and does not decide how long a project may keep its data, so retention must be an explicit choice. It must also work wherever a table lands, not only for one ingestion engine or one table format.

## Decision

1. **One argument, no new decorator.** `retention` is an argument of the existing ingestion decorators (`phlo.ingest.dlt`, `phlo.ingest.sling`, the Airbyte connection decorator). It takes `{"column": ..., "keep": "400d", "snapshots": "30d"}`. `snapshots` is optional. Dbt models opt in with `meta: {"phlo/retention": {...}}`, and `phlo.yaml` takes a `retention:` block (table name to the same keys) for tables Phlo did not create. Omitted, nothing is ever deleted, no job exists and no metadata is added.
2. **Validation is shared.** `phlo.retention.normalize_retention` validates once for every decorator, dbt and `phlo.yaml` (unknown keys, missing `column` or `keep`, malformed durations). A `snapshots` window under 7 days is accepted with a warning (point 5). A mistake fails at decoration or when `phlo.yaml` loads, not at the first scheduled run. The asset records `phlo/retention` metadata (the policy and the landed tables).
3. **Retention acts on the landed table, not on rows in flight.** It does not need an ingestion engine to expose its rows, so every engine that names a landed table gets it, including connector-managed ones (Airbyte) that cannot honour row policies such as `pii`.
4. **Enforcement is a table-store capability.** A table-store plugin declares `supports_row_delete` (age-based row deletion, `RetentionTableStore.count_rows_older_than` and `delete_rows_older_than`) and `supports_snapshot_expiry` (`expire_history`) on its `table_store` capability spec. Core finds the enforcer by reading those declarations and never imports or names an engine. The store formats the age cutoff for the column's own type. When no installed store declares the capability, the run fails with an error built from the lookup: what is installed and what each declares. A `snapshots` window additionally requires `supports_snapshot_expiry`.
5. **History expiry reuses the guarded maintenance path.** The Iceberg store plans an expiry, then executes it bound to the plan token and observed snapshot through whichever `maintenance_executor` capability is installed. A blocked expiry is never forced, and it fails the run, because the deleted rows can still be read. The 7-day safe floor is a recommendation for retention: a shorter `snapshots` window is the user's explicit choice, so it is logged as a warning and honoured (the Trino executor lowers the Iceberg connector's `expire_snapshots_min_retention` for that statement only). Generic maintenance calls (snapshot expiry and orphan-file cleanup) treat an explicit window the same way; only a non-positive window or one under a stricter caller minimum is refused. Expiry removes snapshots and the data files only they reference, so a deleted row stays recoverable by time travel until the snapshot that still holds it is older than `snapshots`.
6. **Scheduled by the orchestrator plugin, on demand from the CLI.** The Dagster extension contributes a `phlo_retention` job and a daily `phlo_retention_daily` schedule (running by default) only when some policy is configured. Each run records what was deleted per table in run output metadata and as an asset observation on the asset that declared the policy. `phlo retention run [--dry-run] [--json]` runs the same code (in the orchestrator's service container, or `--local`); a dry run counts and plans and changes nothing. `phlo retention run` is a mutation under CLI authorization when it is not a dry run.
7. **Orchestrator-neutral loading.** `OrchestratorAdapterPlugin.load_user_workflows` lets the CLI see the project's declared policies without naming an orchestrator.
8. **Advisor.** `phlo doctor --security` reports `data.retention` as info when no retention is configured (it looks at `phlo.yaml`, workflow source and dbt YAML without importing project code).

## Consequences

- The default is unchanged: no policy, no job, no schedule, no deletion.
- Row deletion is irreversible once old snapshots are expired; the dry run is the review step.
- Deletion rewrites data files (copy-on-write), so a large first run on an old table is costly.
- A table store without the capability cannot enforce retention; installing or writing a plugin that declares it is the whole integration.
- Dbt models and tables outside Phlo are covered, but the policy column must exist and be a date or timestamp.

## Amendment (2026-12-08): every table store, and a store per policy

- DuckLake, Delta and ClickHouse table stores declare and implement `RetentionTableStore`, so retention is not tied to Iceberg. ClickHouse keeps no table history: its delete is a synchronous mutation that rewrites parts, so it declares `supports_snapshot_expiry` with an `expire_history` that reports there is nothing to expire. Delta expiry is a vacuum of files only older versions reference; DuckLake's expiry is lake-wide.
- A policy takes an optional `store` key naming the table store that holds the table. Unset, the configured default table store is used, as before. Policies are grouped by store and every named store is resolved before any row is deleted, so a mixed project (lake plus serving store) retains each table where it lives and a wrong store fails closed instead of skipping the table as missing.
