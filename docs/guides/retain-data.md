# Delete data past its retention window

Phlo keeps every row until you say otherwise. Retention is opt-in: you name a timestamp column and a window, and rows older than the window are deleted on a schedule. This guide turns it on for an ingestion asset, previews it, and explains what "really gone" needs.

## Before you start

- An ingestion asset that lands a table with a date or timestamp column (see [ingest data](ingest-data.md)).
- A table-store plugin that declares retention support. The bundled Iceberg store does.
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
def events(partition_date: str):
    ...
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

A policy with an unknown key, a missing `column` or `keep`, or a malformed duration fails when the workflow or `phlo.yaml` loads.

## 2. Preview it

```bash
phlo retention run --dry-run
```

The report lists each table with the rows older than the window and the cutoff used. A dry run changes nothing, including history.

## 3. Run it

```bash
phlo retention run
```

Nothing else is needed for the default schedule: once any policy is configured, a Dagster job `phlo_retention` and a daily schedule `phlo_retention_daily` exist (running by default, at 03:17). Each run records, per table, the rows deleted in the run's output metadata and as an observation on the asset that declared the policy. Pass `--json` for a structured result. Use `--local` to run in the current process instead of the orchestrator's container.

## 4. Verify

```bash
docker exec <project>-trino-1 trino --execute "SELECT count(*), min(event_ts) FROM iceberg.raw.events"
```

Rows older than the window are gone and newer rows are kept.

## What "gone" means

Deleting rows writes a new Iceberg snapshot. The previous snapshot still references the old data files, so the rows remain readable with time travel (and sit in object storage) until that snapshot is expired. With `snapshots` set, each run also expires snapshots older than that window, so a deleted row disappears for good once the snapshot that held it is `snapshots` old. Without `snapshots`, rows are deleted from the current table only. Expiry follows the same safeguards as [table maintenance](maintain-a-table.md): a plan is made first, a window under the recommended 7 days is logged as a warning, and a blocked expiry is reported in the run output rather than forced.

## If retention fails

- `no installed table store declares supports_row_delete` means no table-store plugin says it can delete rows. The message lists what is installed and what each declares. Install one that does, or remove the policy.
- A table that does not exist yet is skipped; any other failure fails that table, is reported, and does not stop the others.
- `phlo doctor --security` lists `data.retention` as info while no retention is configured.
