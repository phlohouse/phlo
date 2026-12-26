# Control how rows are written

When Phlo loads a row it has seen before, it updates it. Other rows are added. If the columns do not match the schema, the run fails. That suits most sources. This guide shows which argument of `@phlo.ingest.dlt` to set when it does not suit yours. Read [Write a load in Python](ingest-data.md) first if you do not have an asset yet.

| Your source | What to set |
| --- | --- |
| Corrects or resends records | Nothing. Rows with the same `unique_key` are updated. A row without a value there fails the load. |
| Sends events that never change | [`merge_strategy="append"`](#append-events-that-never-change) |
| Sends everything each time, and old rows must go | [`merge_strategy="replace"`](#replace-every-row) |
| Has no dates to load by | [`partitioned=False`](#load-a-source-that-has-no-dates) |
| Returns nothing on some days | [`allow_empty`](#days-with-no-data) |
| Can be asked for new rows only | [`dlt.sources.incremental`](#read-only-new-rows) |
| Returns every record on every call | [`change_tracking`](#write-only-what-changed) |
| Publishes numbered versions you must keep | [`merge_strategy="history"`](#preserve-immutable-versions) |
| Sends some bad rows among good ones | [`rejected_rows`](#load-the-good-rows-and-keep-the-bad-ones) |
| Adds or changes columns | [`on_schema_change`](#decide-what-happens-when-the-source-schema-changes) |
| Contains personal data | [`pii`](#hide-personal-data-before-it-is-stored) |

## Append events that never change

`merge_strategy="append"` adds every row without looking for an earlier copy. That is faster, but loading the same day twice can store the same events twice. Use it only when nothing in the data identifies a row.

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

## Replace every row

`merge_strategy="replace"` puts the rows of the load in place of all rows in the table, in one commit. People who read the table see either the old rows or the new ones. A row that the source no longer sends is gone.

```python
@phlo.ingest.dlt(
    table_name="price_list",
    unique_key="sku",
    group="shop",
    validation_schema=PriceSchema,
    partitioned=False,
    merge_strategy="replace",
)
def price_list():
    return load_price_list()
```

Each load must contain the whole table. With a source that sends one day at a time, only that day would be left. If you need to know which rows went away, use [`change_tracking`](#write-only-what-changed) with `soft_delete`. The table store must be able to replace a table. Iceberg, DuckLake and Delta can.

## Load a source that has no dates

By default Phlo loads one day at a time. Reference data, such as a list of countries, has no days. Set `partitioned=False` and leave out the `partition_date` argument:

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

If a source returns no rows for a day, such as a weekend, the run succeeds with status `no_data`. An empty DataFrame or Arrow table counts as no rows too. The table stays as it was, and your checks still run.

- To fail on every empty day, set `allow_empty=False`.
- To decide with your own rule, add a check. It receives the day's rows as a DataFrame, which is empty here: `quality_checks=[lambda frame: None if len(frame) else "no rows"]`.

An asset with `partitioned=False` fails on no rows unless you set `allow_empty=True`, because an empty reference table is usually a broken source.

## Read only new rows

With `dlt.sources.incremental`, each run continues from the last value that the run before it loaded, such as the highest id. Phlo saves that value in `.phlo/state/dlt/`, in one file for each table and partition. It saves it only after the rows are in the table, so if a run fails, the next one reads the same rows again.

- To read the source from the start again, delete the file. Do the same if a run fails because the file cannot be read.
- If you drop the table, Phlo deletes its files and starts from the beginning.
- If your project uses [write-audit-publish](../concepts/write-audit-publish.md) the value counts once the run is published. After a run that was not, the next one reads the same rows again.

## Write only what changed

Some sources return every record on every call. Phlo would then rewrite the whole table on each run. With `change_tracking` it writes only the rows that are new or different, and can mark records that disappeared from the source as deleted:

```python
@phlo.ingest.dlt(
    table_name="papers",
    unique_key="paper_id",
    group="raw",
    validation_schema=PaperSchema,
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

- The source must return every current record on every run, because a missing record counts as deleted.
- A run that returns no rows deletes nothing, so an outage at the source cannot empty the table.
- For a child table built from parent records, `{"soft_delete": {"scope": ["paper_id"]}}` deletes only within the parents that the batch contains.
- `@phlo.ingest.sling` takes the same argument. There, soft deletes need `mode="full-refresh"`, and a `where` clause needs a `scope` that names the columns it filters on.

Your table format must support this. DuckLake, which a [puddle or a pond](run-a-puddle-or-pond.md) uses, does. With one that does not, the run fails before it reads the source. The [reference](../reference/load-options.md#write-only-what-changed) lists every option.

If records contain lists of objects, dlt splits them into child tables such as `papers__authors`. Phlo refuses that run and names the field, because it writes one table per asset. Either store the field as JSON, with `columns={"authors": {"data_type": "json"}}` on the resource, or set `max_table_nesting=0` on the source.

## Load the good rows and keep the bad ones

By default one row that breaks the `validation_schema` fails the whole load. Set `rejected_rows` to load the rows that pass and keep the others in a table of their own:

```python
class OrderSchema(DataFrameModel):
    id: int
    status: str = Field(isin=["paid", "open"])
    amount: float = Field(ge=0)


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="raw",
    validation_schema=OrderSchema,
    rejected_rows={"max_percent": 5},
)
def orders(partition_date: str): ...
```

Rows that break a rule go to `raw.orders_rejected`, each with the row as JSON and the rules it broke. Read them like any other table:

```bash
uv run phlo query "SELECT rejected_row, reasons FROM raw.orders_rejected"
```

```text
{"amount": -4.0, "id": 2, "status": "stolen"}	[{"column": "status", "rule": "is not one of 'paid', 'open'"}, ...]
```

The run succeeds, reports `rows_rejected`, and its `rejected_rows` check shows a warning with the number of rows per rule.

A load still fails, and writes nothing, when:

- more than `max_percent` of its rows are bad. `rejected_rows=True` sets no limit.
- every row is bad.
- the problem is not about one row, such as a missing column.

Loading the same bad row for the same partition again updates its entry instead of adding a second one. An entry is not removed when the source later sends a corrected row, so compare `rejected_at` with your last run, or delete the entries you have dealt with.

Before you turn it on, check these:

- The rejected table holds copies of source rows. If `access_policies` protects the table, phlo refuses to run until an entry for the rejected table masks its `rejected_row` column for the same users. `pii` columns are pseudonymised before rows are checked, so they are in the rejected table as well.
- `retention` on the asset does not cover the rejected table. Give `raw.orders_rejected` its own entry under `retention:` in `phlo.yaml`.
- It cannot be combined with `soft_delete`, because a rejected row would look like one the source no longer has.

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

Each load then does one of three things with a version:

| The source sends | Result |
| --- | --- |
| A new version | It is inserted, and earlier versions stay. |
| A stored version with the same content | It is skipped and counted in `rows_skipped`. |
| A stored version with different content | The run fails and the table is unchanged. `rows_conflicting` counts the conflicts. |

When a version conflicts, correct it at the source. Never overwrite the stored one.

- A version is identified by `entity_key` and `version_key` together, so two exhibits can each have a `V-1`. The decorator still requires `unique_key`.
- If the source supplies its own content hash, use `payload_hash_column="payload_hash"` in place of `payload_columns`, and include the column in the schema.
- Leave arrival times and the `_phlo_` and `_dlt_` columns out of `payload_columns`. They differ on every load.
- Do not deduplicate in the source function, because that hides conflicts.

A table that already holds rows needs a migration first: see [Adopt a history table](../reference/adopt-history-table.md). The [history mode reference](../reference/load-options.md#keep-every-version) states the guarantees for concurrent writers.

## Decide what happens when the source schema changes

By default, a column that is not in the table fails the run before anything is written, and the error names the column. Set `on_schema_change` to choose a different response:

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

`schema_policy` does the same with fewer choices, and is passed straight to the table format. It applies when `on_schema_change` is not set, and you cannot set both.

| Value | Extra columns |
| --- | --- |
| `strict` (default) | Fail the batch. |
| `additive` | Are added as nullable columns. |
| `drop_extra` | Are dropped. Values that do not fit their column still fail. |

The [schema policy reference](../reference/load-options.md#how-rows-are-fitted-to-the-table) covers compatibility and concurrent writers, and [source schema change policy](../reference/load-options.md#when-the-sources-columns-change) covers what Sling and Airbyte support.

### Pass an explicit table schema

If you pass `table_schema`, list only the source's columns. Phlo adds the load columns that every row carries: `_dlt_load_id`, `_dlt_id`, and, while `add_metadata_columns` is on, `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date` and `_phlo_run_id`. A load column that you declare yourself is kept as you wrote it. With `schema_policy="drop_extra"` the schema is used exactly as written, without the load columns.

## Hide personal data before it is stored

Set `pii` to keep the original values of personal data out of your lakehouse. Phlo changes each row before it stores anything, so the original is in neither the table nor the files behind it.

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
| `hash` | A code made from the value and a secret key (HMAC-SHA256). The same value always gives the same code, so you can still join on the column. |
| `drop` | Nothing. Remove the column from `validation_schema` too. `unique_key` cannot be dropped, but it can be hashed. |
| `redact` | `[REDACTED]` for every value that is not null. |

Values are hashed exactly as they arrive, so `Ada@x.com` and `ada@x.com` give different codes. If they should match, change them to lower case in your function first. Empty values stay empty. Name a column as it is called in the table: `email` also covers a source field called `Email`, and `address__city` covers `city` inside `address`. `contacts__email` covers `email` in each row of a list called `contacts`.

**Keep the key.** It is `PHLO_PII_HASH_KEY` in the project's secrets. `phlo services init` makes it, and on a puddle the first load that needs it does. A new key gives new codes, so older rows no longer join to newer ones, and you would have to load the table again. If you set a key yourself, it needs at least 32 characters. [Manage secrets](manage-secrets.md) shows how to read and back up secrets.

`pii` and `on_schema_change` also work on `@phlo.ingest.sling`. Airbyte writes straight to its destination, so Phlo cannot change its rows, and refuses both settings there.

## Related

- [Write a load in Python](ingest-data.md) for the asset itself, schedules, and backfills.
- [Evolve a schema](evolve-a-schema.md) to change a table on purpose.
- [Python API](../reference/python-api.md#phloingestdlt) for every argument and its default.
