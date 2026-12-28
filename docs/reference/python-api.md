# Python API

What you can import from `phlo` in your workflow files, with every option. `phlo workflow create` writes a first file for you, and the [how-to guides](../guides/index.md) use each of these in a full example.

| To do this | Use |
| --- | --- |
| Load data with Python | [`phlo.ingest.dlt`](#phloingestdlt) |
| Copy tables from another database | [`phlo.ingest.sling`](#phloingestsling) |
| Check a table | [`phlo.quality.rules`](#phloqualityrules) or [`phlo.quality.pandera`](#phloqualitypandera) |
| Write files, and send them | [`phlo.export`](#phloexport) |
| Say who owns a table and what readers can expect | [`phlo.publish`, `phlo.contract` and others](#describe-a-table) |
| Read a table into a data frame | [`phlo.read_dataframe`](#read_dataframe) |
| Name a table without knowing where it is stored | [`phlo.ref`](#ref) |
| Compare counts, look for new columns, and other small jobs | [Helper functions](helpers.md) |
| Read your own settings | [`phlo.settings`](#settings) |

SQL models are not written in Python. Use [Phlo Transform](../guides/transform-with-phlo-transform.md), whose options are on [their own page](sql-models.md), or [dbt](../guides/transform-with-dbt.md).

## phlo.ingest.dlt

Loads what your function returns into a table. It comes from the `phlo-dlt` package.

```python
import phlo


@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    group="csv",
    validation_schema=EventsSchema,
)
def load_events(partition_date: str) -> object:
    return read_events(partition_date)
```

The asset is called `dlt_events`, after the table. The function gets the day to load as text, such as `2025-01-15`.

### The table

| Option | Default | Meaning |
| --- | --- | --- |
| `table_name` | required | The table to write. |
| `unique_key` | required | The column that says which row is which. In DuckLake and Delta, a row without a value there fails the load. |
| `group` | required | The group that the asset is shown in. |
| `namespace` | `raw` | The schema that the table is in. |
| `asset_key` | `dlt_<table_name>` | Another name for the asset. |
| `layer` | none | `bronze`, `silver` or `gold`, to sort the asset in Observatory. |
| `table_schema` | from `validation_schema` | The columns and types of the table. Declare only the source's columns: Phlo adds its own. |
| `partition_spec` | none | How the table's files are divided. It depends on the table format, and counts only when the table is made. |
| `add_metadata_columns` | `True` | Adds `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date` and `_phlo_run_id`. |

### What to load, and when

| Option | Default | Meaning |
| --- | --- | --- |
| `partitioned` | `True` | Each run loads one day. With `False`, a run loads everything and the function gets an empty text. |
| `interval_column` | none | Each run loads the rows that changed in one stretch of time, by this column. The function then takes `data_interval`. See [Load data by time interval](../guides/data-intervals.md). |
| `interval_lookback` | none | Starts each interval this much earlier, to catch late rows. |
| `cron` | [`schedules.cron`](configuration.md#schedules) | A schedule, such as `"0 2 * * *"`, or `"never"`. |
| `allow_empty` | see below | Whether a load without rows succeeds. |
| `max_runtime_seconds` | `300` | A run that takes longer is stopped. |
| `max_retries` | `3` | How often to try again after a [temporary failure](#which-failures-are-tried-again). |
| `retry_delay_seconds` | `30` | How long to wait before that. |

Unless you set `allow_empty`, a load by day or by interval may be empty, because quiet days are normal. A load of everything may not.

### How rows are written

| Option | Default | Meaning |
| --- | --- | --- |
| `merge_strategy` | `"merge"` | `append` adds rows. `merge` replaces rows with the same key. `replace` replaces the whole table. `history` keeps every version. |
| `merge_config` | none | Settings for `history`. For `merge`, which row to keep when one load has a key twice: `{"deduplication_method": "last", "deduplication_order_by": "updated_at"}` keeps the newest. |
| `schema_policy` | `"strict"` | What happens to a column that the table does not have. |
| `on_schema_change` | none | What happens when the source's columns change. |
| `change_tracking` | none | Writes only rows that changed. |
| `rejected_rows` | none | Loads the good rows and keeps the bad ones apart. |
| `pii` | none | Hides personal data before it is stored. |
| `retention` | none | Deletes rows after a time. |
| `approve` | `False` | Holds the data back until a person approves it. Needs [write, audit, publish](write-audit-publish.md). |
| `capabilities` | the project's | Another package for this asset only, such as `{"table_store": "iceberg"}`. |

[Load options in detail](load-options.md) has the exact rules of these.

### Checks

| Option | Default | Meaning |
| --- | --- | --- |
| `validation_schema` | none | A Pandera schema. Rows that do not fit it fail the load. |
| `validate` | `True` | `False` skips the schema. |
| `strict_validation` | `True` | `False` turns failures into warnings. |
| `validation_mode` | `"materialized"` | `materialized` and `full` check every row. `sample` checks only the first rows. |
| `validation_sample_size` | `1000` | How many rows `sample` checks. |
| `validation_batch_size` | `65536` | How many rows are checked at once. |
| `quality_checks` | none | Your own functions. Each gets the rows as a data frame and returns a text if something is wrong. |

### For other people

| Option | Default | Meaning |
| --- | --- | --- |
| `owner` | none | The team that owns it. |
| `consumers` | none | Who reads it: names, or [`Consumer`](#consumer) values. |
| `sla` | none | What readers can expect: an [`SLA`](#sla). |
| `freshness_hours` | none | Two numbers: warn after this many hours without a load, and report an error after that many. |

`required_write_ref` and `required_actor` are for Phlo's own use when somebody loads a file in Observatory.

### Which failures are tried again

Only a failure that may go away by itself:

- a connection error, a timeout, or another network error
- an HTTP `5xx`, `408`, `425` or `429`
- a database that reports a connection problem
- `phlo.exceptions.RetryableError`, which you can raise yourself

Everything else fails at once, because the same input would fail again. Raise `phlo.exceptions.NonRetryableError` to stop a retry. This holds for every asset with `max_retries`.

## phlo.ingest.sling

Copies a table or a query result from another database. It comes from the `phlo-sling` package.

```python
import phlo


@phlo.ingest.sling(
    stream_name="public.users",
    table_name="users",
    source_conn="PHLO_POSTGRES",
    group="ingestion",
    mode="incremental",
    update_key="updated_at",
)
def replicate_users(context: object) -> dict[str, str]:
    return {}
```

The function can return Sling settings for this run, such as `{"where": "country = 'GB'"}`.

| Option | Default | Meaning |
| --- | --- | --- |
| `stream_name` | required | What to copy: a table such as `public.users`. |
| `table_name` | required | The table to write. |
| `source_conn` | required | The name of the source's connection. |
| `group` | required | The group that the asset is shown in. |
| `target_conn` | the project's tables | Another place to write to. |
| `object` | none | The name of the table there. |
| `mode` | none | `full-refresh`, `incremental`, `snapshot` or `backfill`. |
| `primary_key` | none | The column or columns that say which row is which. |
| `update_key` | none | The column that says when a row changed. `incremental` needs it. |
| `select` | all | Only these columns. |
| `where` | none | Only rows that match this SQL condition. |
| `source_options`, `target_options` | none | Options passed to Sling as they are. When Sling reads a file, it takes the text `NULL` for an empty value. `source_options={"null_if": ""}` keeps it as text. |
| `max_runtime_seconds` | `600` | A run that takes longer is stopped. |

`cron`, `freshness_hours`, `max_retries`, `retry_delay_seconds`, `owner`, `consumers`, `sla`, `approve`, `on_schema_change`, `pii`, `change_tracking` and `retention` are the same as [above](#phloingestdlt).

Without `target_conn` or `object`, Phlo writes the rows to the project's own tables. With them, Sling writes to that place itself.

## phlo.quality.rules

Checks a table after it was written.

```python
import phlo


@phlo.quality.rules(
    table="raw.events",
    rules=[phlo.not_null("name"), phlo.unique("event_id")],
)
def event_rules() -> None: ...
```

The function gives the check its name. Its body is not used. [Quality checks](quality-checks.md) lists the options and every rule.

## phlo.quality.pandera

The same with check classes, which have more options. It comes from the `phlo-pandera` package.

| Option | Default | Meaning |
| --- | --- | --- |
| `table` | required | The table to check. |
| `checks` | required | A list of [check classes](quality-checks.md#check-classes). |
| `asset_key` | the asset that writes the table | The asset that the check belongs to. |
| `blocking` | `True` | A failure stops the run. |
| `warn_threshold` | `0.0` | Up to this share of bad rows is a warning. |
| `partition_aware` | `True` | Checks the day that was just loaded. |
| `partition_column` | `_phlo_partition_date` | The column that holds the day. |
| `rolling_window_days` | `7` | How many days to check when there is no day. |
| `full_table` | `False` | Checks every row. |
| `query` | none | Your own query, instead of the table. |
| `backend` | the project's | The query engine to use, such as `trino` or `duckdb`. |
| `description` | none | A sentence for people. |
| `owner`, `consumers`, `sla` | none | The same as [above](#for-other-people). |

## phlo.export

Writes a complete set of files, and can send them somewhere. [Export and send files](../guides/export-files.md) is the guide.

| Option | Default | Meaning |
| --- | --- | --- |
| `name` | required | The name of the export and of its folder. |
| `destination` | required | The local folder to write in. |
| `outputs` | required | The files: a name for each, and its path inside the set. |
| `reads` | none | The tables that your function reads, as `schema.table`. The export runs after whatever writes them. |
| `depends_on` | none | Assets that must be loaded first, for a table that Phlo cannot place. |
| `deliver_to` | none | Names from [`exports.destinations`](configuration.md#exports) to send the set to, or `postgres` for the project's own PostgreSQL. |
| `cron` | [`schedules.cron`](configuration.md#schedules) | A schedule, or `"never"`. |
| `group` | `"exports"` | The group that it is shown in. |
| `resources` | none | Resources that your function needs. |
| `max_retries` | `0` | How often to try again after a temporary failure. |
| `retry_delay_seconds` | `30` | How long to wait before that. |
| `metadata` | none | Values to keep with the asset, for tools that read them. |

To export one table as it is, you need no function: see [`exports.tables`](configuration.md#exports).

Your function gets an `ExportContext`:

| Field | Meaning |
| --- | --- |
| `staging_dir` | The folder to write the files in. |
| `run_id` | The run. |
| `runtime` | The orchestrator's context. |
| `upstream_versions` | Fill this in to record which version of each table you read. |

**What readers see.** Phlo copies the finished files to `destination/name/runs/<id>/`, with a manifest that lists their checksums. Then it changes `current.json` to point there. A reader sees the whole old set or the whole new one, never a mix. If your function fails or a file is missing, `current.json` does not change. This holds for a local disk, not for a network drive.

**Read the current set.** `resolve_export_manifest(destination, name)` returns its manifest. Use one manifest for all the files that you read together.

**Send it.** Phlo checks every destination in `deliver_to` before your function starts. It then sends the set to each. If one fails, the others still get theirs, and the run fails. Run it again, or use `uv run phlo exports deliver`. Sending the same set twice does no harm.

**Run it again.** The same run with the same files changes nothing. The same run with other files is refused, because a published set never changes. Old sets are kept until you delete them.

## Describe a table

These say something about a table for other people. They do not write data, and they are not assets that you can run. `uv run phlo governance check` reads them.

### `publish`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Published table. |
| `audience` | `list[str] \| None` | `None` | Intended audience. |
| `owner` | `str \| None` | `None` | Owner. |
| `freshness_hours` | `int \| None` | `None` | Freshness expectation, listed with the dataset. Nothing checks it; use [`observe`](#observe) for that. |
| `depends_on` | `list[AssetDependency] \| None` | `None` | Asset dependencies. |
| `group` | `str` | `"publish"` | Asset group. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Consumers. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `description` | `str \| None` | `None` | Asset description. |
| `approve` | `bool` | `False` | Hold the runs that write this table until a person approves them. `table` can name the table or its asset. It needs assets that load to a branch, so on a puddle or a pond the load is refused. See [write, audit, publish](../concepts/write-audit-publish.md). |

```python
@phlo.publish(table="marts.daily_sales", owner="analytics")
def daily_sales() -> None: ...
```

### `observe`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Observed table. |
| `freshness_hours` | `int \| None` | `None` | The table is late after this many hours without a load. See below. |
| `row_count_change` | `dict[str, float] \| None` | `None` | How much the number of rows may change from one load to the next, as a share. See below. |
| `depends_on` | `list[AssetDependency] \| None` | `None` | Asset dependencies. |
| `group` | `str` | `"observe"` | Asset group. |
| `description` | `str \| None` | `None` | Asset description. |

```python
@phlo.observe(
    table="marts.daily_sales",
    freshness_hours=24,
    row_count_change={"warn": 0.3, "fail": 0.6},
)
def daily_sales_observation() -> None: ...
```

With `freshness_hours`, the table counts as late when nothing has loaded it for that many hours. Observatory shows it as late, and with [alerts](../guides/send-alerts.md) on you get a message. It never fails a run.

- It works for every table that an asset writes, also a dbt or Phlo Transform model. If no asset writes the table, Phlo logs a warning. If several do, the table is late when one of them is.
- If the asset has a `freshness_hours` of its own, the shorter time holds.
- A limit that someone [set in Observatory](../concepts/freshness-and-service-levels.md#how-phlo-does-it) wins over both.

With `row_count_change`, Phlo counts the rows of the table after each load and compares them with the load before. Here a table that grows or shrinks by more than 30% gets a warning, and one that changes by more than 60% fails the run. You can give `warn`, `fail` or both.

- The check is called `row_count_change`. You find it with the other checks of the asset that writes the table, so exactly one asset must write it. With two, Phlo refuses to load the project. With none, it logs a warning.
- The first load has nothing to compare with, so it passes. So does a load after one that left the table empty.
- A load above `fail` is not used for the next comparison. The next one is compared with the last load that was not. If the change was right, raise `fail` for one load. A load that only gets a warning is used.
- With [write, audit, publish](../concepts/write-audit-publish.md), the staged table is compared with the live one, and later loads with what was published. A `phlo try` is compared with the live table too, and changes nothing for later loads.

### `contract`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Contract table. |
| `owner` | `str \| None` | `None` | Owner. |
| `consumers` | `list[Consumer \| str] \| None` | `None` | Consumers. |
| `pii` | `bool` | `False` | Whether the table contains PII. |
| `freshness_hours` | `int \| None` | `None` | Freshness expectation used to build an SLA. |
| `lifecycle` | `str \| None` | `None` | Lifecycle label. |
| `sla` | `SLA \| None` | `None` | Service-level expectations. |
| `metadata` | `dict[str, Any] \| None` | `None` | Additional metadata. |

```python
@phlo.contract(table="marts.daily_sales", owner="analytics")
def daily_sales_contract() -> None: ...
```

### `access`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | Protected table. |
| `roles` | `list[str]` | required | Roles with access. |
| `pii_columns` | `list[str] \| None` | `None` | PII columns. |
| `policy` | `str` | `"read"` | Access policy name. |
| `metadata` | `dict[str, Any] \| None` | `None` | Additional metadata. |

```python
@phlo.access(table="marts.daily_sales", roles=["analyst"])
def daily_sales_access() -> None: ...
```


### Backfills and schedules

[`schedules.cron`](configuration.md#schedules) in `phlo.yaml` sets one time for the whole project. Give a load a time of its own with `cron`:

```python
import phlo
import pandera.pandas as pa


class SalesSchema(pa.DataFrameModel):
    date: str
    sales: int


@phlo.ingest.dlt(
    table_name="daily_sales",
    unique_key="date",
    group="sales",
    validation_schema=SalesSchema,
    cron="0 2 * * *",
)
def daily_sales_source():
    yield {"date": "2025-01-01", "sales": 42}
```

Load a range of days with:

```bash
uv run phlo backfill dlt_daily_sales --start-date 2025-01-01 --end-date 2025-01-07
```

## Values used above

### `Consumer`

Someone who reads a table: `phlo.Consumer(name="analytics", contact="analytics@example.com", usage="Weekly report")`. Only `name` is required.

### `SLA`

What readers can expect:

| Option | Default | Meaning |
| --- | --- | --- |
| `freshness_hours` | none | The table is never older than this. |
| `freshness_column` | none | The column to measure freshness by. With it, [the promise can be checked](quality-checks.md#sla-data-freshness). |
| `freshness_reference_time` | now | Compare with this time instead. |

## Read tables and settings

### `settings`

Returns [your own settings](configuration.md#settings-and-workflows) from `phlo.yaml`. A variable in the environment wins over the file.

```python
settings = phlo.settings("sales")
```

Pass `schema=` with a Pydantic model to check them.

### `read_dataframe`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `query` | `str \| LogicalRelation` | required | SQL query or logical relation. |
| `params` | `list[object] \| tuple[object, ...] \| None` | `None` | Query parameters. |
| `query_engine` | `Any` | `None` | Query-engine override. |
| `runtime` | `Any` | `None` | Runtime context. |
| `schema` | `str \| None` | `None` | Schema override. |
| `schema_class` | `type[Any] \| None` | `None` | Result schema class. |

```python
frame = phlo.read_dataframe("select * from raw.events")
```

### `synthetic_key`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `dialect` | `str` | required | SQL dialect. |
| `fields` | `Iterable[str]` | required | Fields used in the key. |
| `namespace` | `str \| None` | `None` | Optional key namespace. |

```python
key = phlo.synthetic_key(dialect="trino", fields=["tenant_id", "event_id"])
```

### `quote_identifier`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `identifier` | `str` | required | Identifier to quote. |

```python
quoted = phlo.quote_identifier("event_id")
```

### `LogicalRelation`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `asset_key` | `str` | required | Logical asset key. |
| `catalog` | `str \| None` | `None` | Physical catalog. |
| `schema` | `str \| None` | `None` | Physical schema. |
| `table` | `str \| None` | `None` | Physical table. |
| `relation` | `str \| None` | `None` | Complete physical relation. |
| `metadata` | `Mapping[str, Any]` | `field(default_factory=dict)` | Relation metadata. |

```python
relation = phlo.LogicalRelation(asset_key="dlt_events", schema="raw", table="events")
```

### `ref`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str` | required | Asset name. |
| `registry` | `CapabilityRegistry \| None` | `None` | Registry override. |
| `discover` | `bool` | `True` | Discover capabilities before resolving. |

```python
events = phlo.ref("dlt_events")
```

The asset may be in a file that is imported later: the reference is looked up again when its table is needed. SQL text that you build at import, such as `f"SELECT * FROM {phlo.ref('dlt_events')}"`, needs the table at once, so build it inside the function that runs it. A reference to an asset that is not in the project, or that names no table, is an error.

### `source`

| Parameter | Type | Default | Meaning |
| --- | --- | --- | --- |
| `source_name` | `str` | required | Source name. |
| `table_name` | `str` | required | Source table. |
| `registry` | `CapabilityRegistry \| None` | `None` | Registry override. |
| `discover` | `bool` | `True` | Discover capabilities before resolving. |

```python
users = phlo.source("crm", "users")
```

## Names that changed

The [stability policy](stability-policy.md) lists names that will go away, and what to use instead. To rename the decorators that were removed in 0.19.0, run `uv run phlo migrate decorators-2026-05 PATH`.
