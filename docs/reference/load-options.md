# Load options in detail

The exact rules of the options you can give to `@phlo.ingest.dlt` and `@phlo.ingest.sling`. Read [Control how rows are written](../guides/control-how-rows-are-written.md) first: it shows when to use each one.

| Option | What it is for |
| --- | --- |
| [`merge_strategy="history"`](#keep-every-version) | Keep every version of a row. |
| [`on_schema_change`](#when-the-sources-columns-change) | Decide what happens when the source adds or changes a column. |
| [`schema_policy`](#how-rows-are-fitted-to-the-table) | Decide what happens to columns that the table does not have. |
| [`change_tracking`](#write-only-what-changed) | Write only rows that changed, and mark deleted ones. |
| [`rejected_rows`](#keep-bad-rows-apart) | Load the good rows and keep the bad ones apart. |
| [`pii`](#hide-personal-data-as-it-is-loaded) | Hide or drop personal data before it is stored. |
| [`retention`](#delete-old-rows) | Delete rows after a time. |

A wrong option raises `PhloConfigError` when Phlo reads your workflow, before anything is loaded. An option that your table format cannot do fails before the source is read. Phlo never ignores one silently.

| | dlt | Sling | Airbyte |
| --- | --- | --- | --- |
| `merge_strategy="history"` | Yes | No | No |
| `schema_policy` | Yes | No | No |
| `on_schema_change` | Yes | Yes | No |
| `change_tracking` | Yes | Yes | No |
| `rejected_rows` | Yes | No | No |
| `pii` | Yes | Yes | No |
| `retention` | Yes | Yes | Yes |

With `pii` or `on_schema_change`, Sling writes to a temporary file first. Phlo applies the option there and then writes the table. `tgt_conn` and `tgt_object` are ignored in that case, and the key can have only one column.

## Keep every version

`merge_strategy="history"` adds a row for each version of a thing and never changes one that is there. It needs Iceberg as the table format.

```python
import phlo


@phlo.ingest.dlt(
    table_name="prices",
    unique_key="product_id",
    group="shop",
    merge_strategy="history",
    merge_config={
        "entity_key": "product_id",
        "version_key": "changed_at",
        "payload_columns": ["price", "currency"],
    },
)
def prices(partition_date: str): ...
```

| `merge_config` key | Meaning |
| --- | --- |
| `entity_key` | The column that says which thing it is. |
| `version_key` | The column that says which version it is. |
| `payload_columns` | The columns to compare when a version arrives again. |
| `payload_hash_column` | Instead of `payload_columns`: a column with a hash that you made. |

What happens to a row that arrives:

| The row | Result |
| --- | --- |
| A new version | Added. |
| A version that is there, with the same values | Skipped. The first copy stays. |
| A version that is there, with other values | The whole load is refused, and nothing is written. |

Rules:

- The key columns and the hash cannot be empty. Columns that start with `_phlo_` or `_dlt_` cannot be keys.
- Versions can arrive in any order. Phlo does not say which one is the latest: sort by `version_key` when you read.
- All rows of one load are compared in memory, so a load must fit there.
- The first load writes the four settings into the table. A table that already has rows is refused: [adopt it](adopt-history-table.md) first. To change the settings later you need a migration.
- Do not write to the table in any other way at the same time. Ordinary writes do not know these rules.

The run records `rows_inserted`, `rows_skipped`, `rows_conflicting` and `rows_deleted`, which is always 0.

If another load changes the table meanwhile, Phlo reads it again and starts over, at most three times. If the connection breaks while Phlo commits, it cannot know whether the write arrived. It then reads the table, records what it found, and fails with `HistoryCommitUnknownError`. Run the load again: rows that did arrive are skipped.

## When the source's columns change

`on_schema_change` decides what happens when new data does not look like the table.

| Value | A new column | A value of another type |
| --- | --- | --- |
| `evolve` | Is added. Older rows are empty there. | Goes into a new column of its own. |
| `freeze` | The load fails. Nothing is written. | The load fails. Nothing is written. |
| `discard_columns` | Is left out. The rows are loaded. | The value is left out. The row is loaded. |
| `discard_rows` | The rows that have it are left out. | The row is left out. |

Without the option, [`schema_policy`](#how-rows-are-fitted-to-the-table) decides alone, and an extra column fails the load.

- The first load is never refused, because it makes the table.
- `freeze` reports one problem at a time as a `SchemaChangeError` that names the table and the column. Fix it and run again.
- No value changes the type of an existing column. Use [a migration](../guides/evolve-a-schema.md) for that.
- If the source has several resources, only the one named like the table is checked.
- The function must return a `@dlt.resource`, a `@dlt.source` or a generator. A resource that chooses its table row by row is refused.
- You cannot also set `schema_policy` to something else than its default.

## How rows are fitted to the table

`schema_policy` decides what happens to columns that the table does not have.

| Value | An extra column |
| --- | --- |
| `strict` (the default) | The load fails and says which column. |
| `additive` | Is added to the table. It must allow empty values. |
| `drop_extra` | Is left out. |

In all three, Phlo puts the columns in the table's order and fills missing optional columns with empty values. A missing required column fails the load.

- In DuckLake, a new column in which every value is empty is not added yet, because its type is not known. It is added with its first value.
- In DuckLake, a column whose name differs from the table's only in capitals, such as `ID` and `id`, fails the load.

| Conversion | Allowed |
| --- | --- |
| A small whole number to a bigger type | Yes |
| A whole number to a floating-point type | Only if no digit is lost |
| A number to a `Decimal` column | Only if no digit is lost |
| A number to a smaller type | No, even if the values would fit |
| A floating-point number to a whole number | No |
| Text to a number | No |
| A time that would lose precision | No |

A `Decimal` field in your schema becomes a `decimal(38, 9)` column, and accepts numbers that such a column holds without losing a digit. For another size, use Pandera's own type:

```python
from pandera.engines.pandas_engine import Decimal

amount: Decimal = Field(dtype_kwargs={"precision": 10, "scale": 2})
```

A new column and the rows that use it are written together. If the load fails, the column is not added either.

Kafka loads have the same option, with `additive` as the default. A batch that fails is read again from Kafka, because its position is not saved.

## Write only what changed

`change_tracking=True` compares each row with the one in the table and writes it only if something is different. A run without changes writes nothing.

```python
change_tracking = {
    "hash_exclude": ["fetched_at"],
    "soft_delete": True,
    "current_view": True,
}
```

| Key | Meaning |
| --- | --- |
| `hash_exclude` | Columns to leave out of the comparison, such as the time of the download. They are still stored when the row changes. |
| `soft_delete` | A row that is no longer in the source gets a time in `_phlo_deleted_at`. If it comes back, it is live again. |
| `soft_delete: {"scope": ["parent_id"]}` | The same, but only among the parents that this load contains. |
| `current_view` | Makes a view, `<schema>_current.<table>`, that shows only rows that are not deleted. |

Rules:

- It needs exactly one key column, and with dlt also `merge_strategy="merge"`.
- With `soft_delete`, every load must contain **all** rows of the source. Sling needs `mode="full-refresh"`. A Sling `where` needs a `scope` with the columns it filters on.
- A load without any rows deletes nothing. An empty answer is far more often a fault in the source than a source that is really empty.
- Of the bundled table formats, DuckLake can do this.

The run records `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`.

## Keep bad rows apart

`rejected_rows=True` loads the rows that fit `validation_schema` and puts the others in `<table>_rejected`. `rejected_rows={"max_percent": 5}` also fails the load when more than 5% are bad.

| Column of `<table>_rejected` | Meaning |
| --- | --- |
| `rejected_row` | The row, as JSON. |
| `reasons` | A JSON list of `{"column", "rule"}`. `column` is empty for a rule about the whole row. |
| `partition_key`, `run_id`, `rejected_at` | The load that rejected it. |
| `rejection_id` | A key made from the row and its day, so that a repeated load does not store it twice. |

It needs a `validation_schema`, and does not work with `validate=False` or `validation_mode="sample"`. With [write, audit, publish](write-audit-publish.md), both tables are published together or not at all. Without it, the bad rows are written first. If writing the good ones then fails, run the load again.

It works with Iceberg, DuckLake, Delta and ClickHouse.

## Hide personal data as it is loaded

`pii` names columns and what to do with them, before anything is stored:

```python
pii = {"email": "hash", "phone": "redact", "date_of_birth": "drop"}
```

| Action | Result |
| --- | --- |
| `hash` | A code instead of the value. The same value always gives the same code, so you can still count and join. |
| `redact` | A fixed text instead of the value. |
| `drop` | No column. |

- The code is made with a secret key, `PHLO_PII_HASH_KEY`, which must have at least 32 characters. `phlo services init` makes one, and on a puddle the first load that needs it does. Where phlo cannot make it, the load stops before it reads the source, and you set it with `phlo secrets set`. If you change the key, the codes change too.
- Empty values stay empty.
- You cannot drop the key column, or a column that your schema still lists.
- Name columns as they are called in the table. `email` also covers a source field called `Email`. With dlt, `address__city` covers `city` inside `address`.
- With dlt, a column that is not in the data is ignored. With Sling, it stops the load.

[ADR 0081](../architecture/decisions/0081-opt-in-pii-pseudonymisation-at-ingest.md) records why it works this way.

## Delete old rows

`retention` deletes rows after a time:

```python
retention = {"column": "happened_at", "keep": "400d", "snapshots": "30d"}
```

| Key | Meaning |
| --- | --- |
| `column` | The date or time that says how old a row is. |
| `keep` | Rows older than this are deleted. A number and `s`, `m`, `h`, `d` or `w`. |
| `snapshots` | Also delete old versions of the table. At least `7d`. Without it, deleted rows can still be read in old versions. |
| `store` | The table format that holds the table, if the project has several. |

Nothing is deleted unless you ask. Dagster then does it every day. To do it now, or only look:

```bash
uv run phlo retention run --dry-run
uv run phlo retention run
```

Iceberg, DuckLake, Delta and ClickHouse can do this. A dbt model sets the same keys in `meta: {"phlo/retention": {...}}`, and [`retention` in `phlo.yaml`](configuration.md#retention) covers tables that Phlo did not create. One table cannot have two different rules. [Delete old data](../guides/retain-data.md) has the full steps.

## For authors of a table format

A package says which of these options its tables support. See [Plugin API](plugin-api.md#store-tables).
