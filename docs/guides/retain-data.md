# Delete data past its retention window

phlo keeps every row until you say otherwise. This guide deletes rows once they reach a certain age, every day, without you having to think about it. You name a date column and how long to keep rows.

## Before you start

You need a table with a date or time column. On a pond or a lake, start the services first. It works with Iceberg, DuckLake, Delta and ClickHouse tables.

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
- `snapshots` is optional, and important if the data must really be gone. Without it, older versions of the table still contain the deleted rows. See [What "gone" means](#what-gone-means). Use `7d` or more, so that you can still undo a mistake.

The same argument works on `phlo.ingest.sling` and the Airbyte connection decorator (for Airbyte it applies to every table in `tables`, which all need that column).

For a dbt model, put the policy in the model's `meta`:

```yaml
models:
  - name: events_clean
    meta:
      phlo/retention: {column: event_ts, keep: 400d}
```

For a table phlo did not create, add it to `phlo.yaml`:

```yaml
retention:
  legacy.events:
    column: created_at
    keep: 90d
    snapshots: 30d
```

The `phlo.yaml` block is also how phlo-transform models opt in: name the model's target table there.

If you keep tables in more than one place, for example Iceberg and ClickHouse, add `store` to say where this one is:

```yaml
retention:
  marts.daily_usage:
    column: day
    keep: 90d
    store: clickhouse
```

## 2. Preview it

```bash
uv run phlo retention run --dry-run
```

This changes nothing. It lists each table, the date before which rows would be deleted, and how many there are. Check these numbers before you go on. Deleted rows cannot be brought back once their history is gone.

## 3. Run it

```bash
uv run phlo retention run
```

From now on this also happens by itself every day at 03:17, while phlo is running. It is one of [phlo's own jobs](upkeep.md), so it is not among your runs. `uv run phlo upkeep` shows when it runs next, and how many rows it deleted the last time. To choose another time:

```bash
uv run phlo upkeep set old-data --at "0 1 * * *"
```

## 4. Verify

```bash
uv run phlo query "SELECT count(*), min(event_ts) FROM raw.events"
```

The oldest row should be newer than the date from step 2.

## What "gone" means

Iceberg, DuckLake and Delta keep old versions of a table. When you delete rows, they disappear from the table, but the older versions still have them, and anyone who asks for such a version can read them.

With `snapshots: 30d`, phlo also deletes versions older than 30 days, together with their files. So a row is really gone 30 days after it was deleted from the table. Without `snapshots`, it never is.

Rows that never reached the table, from a load that failed, stay in the bucket for seven days, or for `snapshots` if that is longer: until then, phlo cannot tell them from a load that is still running.

Copies elsewhere, such as backups and exports, are not touched.

## Which stores enforce it

| Store | How rows are deleted | How `snapshots` works |
| --- | --- | --- |
| Iceberg | PyIceberg | Uses [table maintenance](maintain-a-table.md). A file is deleted only when no branch, tag or recent version uses it |
| DuckLake | DuckDB | DuckLake has one history for all tables, so old versions of **every** table are deleted |
| Delta | Delta `DELETE` | Deletes files that only old versions use |
| ClickHouse | `ALTER TABLE ... DELETE` | Not needed. ClickHouse keeps no old versions, so rows are gone at once |

The column can be a date or a timestamp. In DuckLake, Delta and ClickHouse it can also be text such as `2026-12-01`. Retention stops and deletes nothing if any text starts another way, such as `25/12/2026`, because such text does not sort by age.

In DuckLake, `snapshots` also writes the files that held deleted rows again without them. DuckLake's catalogue keeps the smallest and largest value of each column, and one of these can still come from a deleted row.

A package for another store can support this by declaring `supports_row_delete`, and `supports_snapshot_expiry` for `snapshots`.

## If retention fails

- `retention names table store 'x', which is not installed`: check the name in `store`, or leave it out.
- `no installed table store declares supports_row_delete`: the store you use cannot delete rows. Remove the policy or use another store.
- If one table fails, the others are still done. A table that does not exist yet is skipped.
