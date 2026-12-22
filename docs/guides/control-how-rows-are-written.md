# Control how rows are written

By default an ingestion asset updates rows it has seen before, inserts the rest, and refuses a batch whose columns do not match the schema. This guide covers the arguments of `@phlo.ingest.dlt` that change that. Read [Ingest data](ingest-data.md) first if you do not have an asset yet.

| Your source | What to set |
| --- | --- |
| Corrects or resends records | Nothing. The default merge on `unique_key` handles it. |
| Sends events that never change | [`merge_strategy="append"`](#append-events-that-never-change) |
| Has no dates to load by | [`partitioned=False`](#load-a-source-without-partitions) |
| Returns nothing on some days | [`allow_empty`](#days-with-no-data) |
| Can be asked for new rows only | [`dlt.sources.incremental`](#read-only-new-rows) |
| Returns every record on every call | [`change_tracking`](#write-only-what-changed) |
| Publishes numbered versions you must keep | [`merge_strategy="history"`](#preserve-immutable-versions) |
| Adds or changes columns | [`on_schema_change`](#decide-what-happens-when-the-source-schema-changes) |
| Contains personal data | [`pii`](#pseudonymise-personal-data-before-it-lands) |

## Append events that never change

`merge_strategy="append"` writes every row as a new row, without looking for earlier ones. It is faster than a merge, but a retry of the same partition can write the same events twice, so use it only when the source cannot be merged on a key.

```python
@phlo.ingest.dlt(
    table_name="clicks",
    unique_key="click_id",
    group="api",
    validation_schema=ClickSchema,
    merge_strategy="append",
)
def clicks(partition_date: str): ...
```

## Load a source without partitions

Reference data, such as a list of countries, has no natural date. Set `partitioned=False` and leave out the `partition_date` argument:

```python
@phlo.ingest.dlt(
    table_name="countries",
    unique_key="code",
    group="reference",
    validation_schema=CountrySchema,
    partitioned=False,
)
def countries():
    return load_country_list()
```

Run it without `--partition`:

```bash
uv run phlo materialize dlt_countries
```

## Days with no data

A partitioned source that returns no rows for a day, such as a weekend, succeeds with status `no_data`. The table is unchanged and the asset's checks still run.

- To fail on every empty day, set `allow_empty=False`.
- To decide per asset, add a check. `quality_checks` receive an empty frame that has the table's columns, so `lambda frame: None if len(frame) else "no rows"` fails an empty day.

An asset with `partitioned=False` fails on no rows unless you set `allow_empty=True`, because an empty reference table is usually a broken source.

## Read only new rows

A source that uses `dlt.sources.incremental` continues from the last value it loaded. Phlo keeps that cursor in `.phlo/state/dlt/`, one file per table and partition, and moves it only after the table was written. A load that fails validation is read again on the next run.

- To start over, delete the file. A cursor file that cannot be read fails the run.
- If the table no longer exists, the cursors of all its partitions are dropped and the source is read from its start.
- If a [WAP](govern-a-dataset.md) candidate was rejected, delete the file too. The cursor has already moved past the rows that were never published.

## Write only what changed

A source that hands back every record on every call (a full refetch) makes a plain merge rewrite the whole table each run. Set `change_tracking` to write only new or changed rows, and to mark records the source no longer returns as deleted:

```python
@phlo.ingest.dlt(
    table_name="papers",
    unique_key="paper_id",
    group="raw",
    change_tracking={
        "hash_exclude": ["fetched_at"],  # changes every call, so not a real change
        "soft_delete": True,  # keys missing from the batch get _phlo_deleted_at
        "current_view": True,  # raw_current.papers: live rows only
    },
)
def papers(partition_date: str): ...
```

`change_tracking=True` turns on the comparison alone. Each run reports `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`, and a run in which nothing changed commits nothing.

Before you turn on `soft_delete`, check these:

- Every run must return all the live records, because a missing record counts as deleted.
- A run that returns no rows deletes nothing, so an outage at the source cannot empty the table.
- For a child table built from parent records, `{"soft_delete": {"scope": ["paper_id"]}}` deletes only within the parents that the batch contains.
- `@phlo.ingest.sling` takes the same argument. There, soft deletes need `mode="full-refresh"`, and a `where` clause needs a `scope` that names the columns it filters on.

The table store must support change tracking. DuckLake does. A store that does not is refused before the source is read. The [reference](../reference/python-api.md#change-tracking) lists every option.

If records contain lists of objects, dlt splits them into child tables such as `papers__authors`. Phlo refuses that run and names the field, because it writes one table per asset. Either store the field as JSON, with `columns={"authors": {"data_type": "json"}}` on the resource, or set `max_table_nesting=0` on the source.

## Preserve immutable versions

Some sources publish numbered versions of a record, and may send an old version again. `merge_strategy="history"` keeps every version once, and refuses a version whose content has changed since it was stored. It needs the Iceberg table store (`phlo-iceberg`).

Name the two columns that identify a version, and the columns that hold its content:

```python
import dlt
import phlo
from pandera.pandas import DataFrameModel


class ExhibitVersionSchema(DataFrameModel):
    exhibit_id: str
    version_id: str
    description: str


@phlo.ingest.dlt(
    table_name="exhibit_versions",
    unique_key="exhibit_id",
    group="museum",
    validation_schema=ExhibitVersionSchema,
    merge_strategy="history",
    merge_config={
        "entity_key": "exhibit_id",
        "version_key": "version_id",
        "payload_columns": ["description"],
    },
)
def exhibit_versions(partition_date: str):
    return dlt.resource(
        [
            {
                "exhibit_id": "E-42",
                "version_id": "V-1",
                "description": "Bronze compass",
            }
        ],
        name="exhibit_versions",
        write_disposition="append",
    )
```

What happens on each load:

| The batch contains | Result |
| --- | --- |
| A new version | It is inserted, and earlier versions stay. |
| A stored version with the same content | It is skipped and counted in `rows_skipped`. |
| A stored version with different content | The run fails and the table is unchanged. `rows_conflicting` counts the conflicts. |

When a version conflicts, correct it at the source. Never overwrite the stored one.

- A version is identified by `entity_key` and `version_key` together, so two exhibits can each have a `V-1`. The decorator still requires `unique_key`.
- If the source supplies its own content hash, use `payload_hash_column="payload_hash"` in place of `payload_columns`, and include the column in the schema.
- Leave arrival times and the `_phlo_` and `_dlt_` columns out of `payload_columns`. They differ on every load.
- Do not deduplicate in the source function, because that hides conflicts.

A table that already holds rows needs a migration first: see [Adopt a history table](adopt-history-table.md). The [history mode reference](../reference/python-api.md#immutable-history-mode) states the guarantees for concurrent writers.

## Decide what happens when the source schema changes

The first load defines the table, and every later batch is compared with it. By default a batch with an unexpected column fails before anything is written, and the error names the column. Set `on_schema_change` to choose a different response for one source:

```python
@phlo.ingest.dlt(
    table_name="watering",
    unique_key="event_id",
    group="raw",
    validation_schema=Watering,
    on_schema_change="evolve",
)
def watering(partition_date: str): ...
```

| Value | A new column in the source |
| --- | --- |
| `freeze` | Fails the run and names the column. The table stays as it was. |
| `evolve` | Is added to the table as a nullable column. Earlier rows read null. |
| `discard_columns` | Is dropped, and the rest of the row is loaded. |
| `discard_rows` | Causes the rows that carry it to be dropped. The other rows are loaded. |

The same choice applies to a value that no longer fits its column's type, but Phlo never changes the type of an existing column by itself. For renames, drops, type changes and nullability, use an [explicit schema migration](manage-catalog-branches-and-migrations.md).

After a `freeze` failure, decide whether you want the column. Switch to `evolve` or `discard_columns`, or have the source changed back, then run the partition again.

### Schema policy

`schema_policy` is the table store's own setting, and it applies when `on_schema_change` is not set. You can set one or the other, not both.

| Value | Extra columns |
| --- | --- |
| `strict` (default) | Fail the batch. |
| `additive` | Are added as nullable columns. |
| `drop_extra` | Are dropped. Values that do not fit their column still fail. |

The [schema policy reference](../reference/python-api.md#iceberg-write-schema-policies) covers compatibility and concurrent writers, and [source schema change policy](../reference/python-api.md#source-schema-change-policy) covers what Sling and Airbyte support.

### Pass an explicit table schema

If you pass `table_schema`, list only the source's columns. Phlo adds the load columns that every row carries: `_dlt_load_id`, `_dlt_id`, and, while `add_metadata_columns` is on, `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date` and `_phlo_run_id`. A load column that you declare yourself is kept as you wrote it. With `schema_policy="drop_extra"` the schema is used exactly as written, without the load columns.

## Pseudonymise personal data before it lands

Set `pii` to keep raw personal data out of the lakehouse. Phlo changes each row before anything is staged, so neither the object store nor the table ever holds the original value.

```python
@phlo.ingest.dlt(
    table_name="customers",
    unique_key="customer_id",
    group="raw",
    validation_schema=Customer,  # describes the stored shape, so it omits dropped columns
    pii={"email": "hash", "phone": "drop", "city": "redact"},
)
def customers(partition_date: str): ...
```

| Action | What is stored |
| --- | --- |
| `hash` | A keyed HMAC-SHA256 digest. Equal inputs give equal digests across the project, so the column still joins, and nobody can recover the value without the key. |
| `drop` | Nothing. Remove the column from `validation_schema` too. `unique_key` cannot be dropped, but it can be hashed. |
| `redact` | `[REDACTED]` for every value that is not null. |

Values are hashed exactly as they arrive, so `Ada@x.com` and `ada@x.com` give different digests. Normalise them in the source function if they should match. Only top-level columns are covered, and nulls stay null.

**Keep the key.** It is `PHLO_PII_HASH_KEY` in the project's secrets, and `phlo services init` generates it. A new key gives new digests, so rows loaded before the change no longer join to rows loaded after it. Changing the key means loading the table again. Without a key of at least 32 characters the run fails before it reads the source. [Manage secrets](manage-secrets.md) shows how to read and back up secrets.

`pii` and `on_schema_change` also work on `@phlo.ingest.sling`. Airbyte writes straight to its destination, so Phlo cannot change its rows, and refuses both settings there.

## Related

- [Ingest data](ingest-data.md) for the asset itself, schedules, and backfills.
- [Evolve a schema](evolve-a-schema.md) to change a table on purpose.
- [Python API](../reference/python-api.md#phloingestdlt) for every argument and its default.
