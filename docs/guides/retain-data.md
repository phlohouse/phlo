# Delete data past its retention window

Phlo keeps every row until you say otherwise. Retention is opt-in: you name a timestamp column and a window, and rows older than the window are deleted on a schedule. This guide turns it on for an ingestion asset, previews it, and explains what "really gone" needs.

## Before you start

- An ingestion asset that lands a table with a date or timestamp column (see [ingest data](ingest-data.md)).
- A table-store plugin that declares retention support. Iceberg, DuckLake, Delta and ClickHouse all do (see [which stores enforce it](#which-stores-enforce-it)).
- The stack running (`phlo services start`).

## 1. Set a retention policy

Add `retention` to the ingestion decorator:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    group="raw",
    validation_schema=Events,
    retention={"column": "event_ts", "keep": "400d", "snapshots": "30d"},
)
def events(partition_date: str): ...
```

- `column` is the date or timestamp column rows are aged by.
- `keep` is how old a row may get before it is deleted. Use an integer and a unit: `s`, `m`, `h`, `d` or `w`.
- `snapshots` is optional. It also expires table history older than that window, so the deleted rows are not still readable by time travel and their data files leave object storage. `7d` or more is recommended: a shorter window is honoured, with a warning, and deleted rows become unrecoverable sooner.

The same argument works on `phlo.ingest.sling` and the Airbyte connection decorator (for Airbyte it applies to every table in `tables`, which all need that column).

For a dbt model, put the policy in the model's `meta`:

```yaml
models:
  - name: events_clean
    meta:
      phlo/retention: {column: event_ts, keep: 400d}
```

For a table Phlo did not create, add it to `phlo.yaml`:

```yaml
retention:
  legacy.events:
    column: created_at
    keep: 90d
    snapshots: 30d
```

The `phlo.yaml` block is also how Phlo Transform models opt in: name the model's target table there.

A project that writes to more than one table store (for example Iceberg for the lake and ClickHouse for serving) adds `store` to say which one holds the table. Without it, the project's configured table store is used:

```yaml
retention:
  marts.daily_usage:
    column: day
    keep: 90d
    store: clickhouse
```

Every named store is checked before anything is deleted, so a store that is missing or does not declare retention fails the run without touching any table.

A policy with an unknown key, a missing `column` or `keep`, or a malformed duration fails when the workflow or `phlo.yaml` loads.

## 2. Preview it

```bash
uv run phlo retention run --dry-run
```

The report lists each table with the rows older than the window and the cutoff used. A dry run changes nothing, including history.

## 3. Run it

```bash
uv run phlo retention run
```

Nothing else is needed for the default schedule: once any policy is configured, a Dagster job `phlo_retention` and a daily schedule `phlo_retention_daily` exist (running by default, at 03:17). Each run records, per table, the rows deleted in the run's output metadata and as an observation on the asset that declared the policy. Pass `--json` for a structured result. Use `--local` to run in the current process instead of the orchestrator's container.

## 4. Verify

Query the table with your query engine, for example on the default stack:

```bash
docker exec <project>-trino-1 trino --execute "SELECT count(*), min(event_ts) FROM iceberg.raw.events"
```

Rows older than the window are gone and newer rows are kept. Each table's line in the run report names the store that enforced it.

## What "gone" means

In a lakehouse table format, deleting rows writes a new version of the table. Earlier versions still reference the old data files, so the rows remain readable with time travel (and sit in object storage) until that history is expired. With `snapshots` set, each run also expires history older than that window, so a deleted row disappears for good once the version that held it is `snapshots` old. Without `snapshots`, rows are deleted from the current table only. A window under the recommended 7 days is logged as a warning.

## Which stores enforce it

A table store enforces retention when it declares `supports_row_delete` (and `supports_snapshot_expiry` for `snapshots`). Core never names a store, so a third-party table-store plugin that declares both works the same way.

| Store | Row delete | `snapshots` expiry |
| --- | --- | --- |
| Iceberg | Delete through PyIceberg | Planned and executed through the guarded [table maintenance](maintain-a-table.md) path: snapshots older than the window leave the metadata, then files no live state reaches are deleted (on Nessie, live states are every branch and tag head plus the commits inside the window). A blocked expiry is reported, not forced |
| DuckLake | `DELETE` through DuckDB | `ducklake_expire_snapshots`. DuckLake keeps one history for the whole lake, so history older than the window is expired for every table |
| Delta | Delta `DELETE` | Vacuum of data files that only versions older than the window reference |
| ClickHouse | `ALTER TABLE ... DELETE`, waiting until the parts are rewritten | Nothing to expire: ClickHouse keeps no table history, so the delete is already final |

Retention compares the column with the cutoff in the column's own type: date, timestamp, timestamp with time zone, or an ISO-8601 date string (DuckLake, Delta and ClickHouse).

## If retention fails

- `retention names table store 'x', which is not installed` (or `does not declare ...`) means a policy's `store` names a store that cannot enforce it. Fix the name, install the plugin, or leave `store` out.
- `no installed table store declares supports_row_delete` means no table-store plugin says it can delete rows. The message lists what is installed and what each declares. Install one that does, or remove the policy.
- A table that does not exist yet is skipped; any other failure fails that table, is reported, and does not stop the others.
- `phlo doctor --security` lists `data.retention` as info while no retention is configured.
