# Quality checks

Every check you can attach to a table, with its options. [Add quality checks](../guides/add-quality-checks.md) shows how to write and run your first one, and [Data quality](../concepts/data-quality.md) explains what to check.

There are two ways to write a check:

| Way | Use it when |
| --- | --- |
| **Rules**, with `@phlo.quality.rules` | A rule in the first table below says what you need. Start here. |
| **Check classes**, with `@phlo.quality.pandera` | You need more: allow a few bad rows, match a pattern, write SQL, or compare two tables row by row. |

## Rules

```python
import phlo


@phlo.quality.rules(
    table="raw.orders",
    rules=[
        phlo.not_null("order_id"),
        phlo.unique("order_id"),
        phlo.accepted_values("status", ["open", "closed"]),
    ],
)
def orders_are_valid() -> None: ...
```

| Rule | Passes when |
| --- | --- |
| `not_null("a", "b")` | None of these columns has an empty value. |
| `unique("a", "b")` | No two rows have the same values in all of these columns. |
| `grain("a", "b")` | The same as `unique`, and none of the columns is empty. |
| `accepted_values("a", [...])` | Every value is in the list. Empty values are left to `not_null`. |
| `range_between("a", min_value=0, max_value=10)` | Every value is between the two. Both ends are allowed, and you can leave one out. |
| `freshness("a", hours=24)` | The newest time in the column is at most this old. |
| `reconcile_aggregate(...)` | A total is the same in two tables. [Compare a total](#compare-a-total-in-two-tables) lists its options. |

`@phlo.quality.rules` takes these options:

| Option | Default | Meaning |
| --- | --- | --- |
| `table` | required | The table to check. |
| `rules` | required | The rules. |
| `blocking` | `True` | A failure stops the run. With `False` it is a warning. |
| `full_table` | `False` | Reads every row. Without it, a table that is loaded by day is checked for the day that was just loaded, or for the last seven days when the run has no day. A table without the column `_phlo_partition_date`, such as one that a model builds, is always read as a whole. |
| `asset_key` | the asset that writes the table | The asset that the check belongs to. |
| `provider_name` | `"pandera"` | The package that runs the check. |

### One row for each thing

`grain` states what one row of the table is. `grain("tenant_id", "order_id")` means one row for each order of each tenant. An empty table passes. A missing column fails.

### Compare a total in two tables

`reconcile_aggregate` catches rows that were lost or doubled between two tables:

```python
phlo.reconcile_aggregate(
    name="revenue_matches_orders",
    source="raw.orders",
    source_column="amount",
    target_column="revenue",
    absolute_tolerance=0.01,
)
```

| Option | Default | Meaning |
| --- | --- | --- |
| `name` | required | A name for the result. |
| `source` | required | The table to compare with, or `phlo.ref("asset")`. The other table is the one in the decorator. |
| `source_column` | required | The number column in the source. |
| `target_column` | required | The number column in the checked table. |
| `aggregate` | `"sum"` | `sum`, `avg`, `min`, `max` or `count`. `count` counts values that are not empty. |
| `source_filters` | none | Only source rows with these values, such as `{"status": "paid"}`. |
| `target_filters` | none | The same for the checked table. |
| `source_partition_column` | the decorator's | The day column in the source, if it has another name. |
| `absolute_tolerance` | `0.0` | How far apart the totals may be. |

Know this before you rely on it:

- Both tables are read for the same day. Without a day, both are read for the last seven days.
- If a table has no rows, or only empty values, `sum`, `avg`, `min` and `max` have no answer, and the check fails. `count` gives zero, which can pass.
- A missing table or column fails the check. It is never skipped.
- Phlo does not work out that the source must be loaded first. Declare that order yourself.
- Both tables must be in the same catalogue. If you need your own query, make a view and name it.

## Check classes

```python
import phlo
from phlo_pandera import NullCheck, RangeCheck


@phlo.quality.pandera(
    table="raw.orders",
    checks=[
        NullCheck(columns=["customer_id"], allow_threshold=0.01),
        RangeCheck(column="amount", min_value=0),
    ],
)
def orders_quality() -> None: ...
```

A table without rows passes, except for `CountCheck(min_rows=1)` and the checks that [compare two tables](#compare-two-tables).

`allow_threshold` is the share of rows that may fail: `0.01` is one in a hundred. It is `0.0` unless you change it.

| Check | Options | Passes when |
| --- | --- | --- |
| `NullCheck` | `columns`, `allow_threshold` | The columns have no empty values. |
| `UniqueCheck` | `columns`, `allow_threshold` | No two rows have the same values in these columns. |
| `RangeCheck` | `column`, `min_value`, `max_value`, `allow_threshold` | Every number is between the two. |
| `PatternCheck` | `column`, `pattern`, `allow_threshold`, `case_sensitive=True` | Every text matches the regular expression. |
| `CountCheck` | `min_rows`, `max_rows` | The number of rows is between the two. |
| `FreshnessCheck` | `timestamp_column`, `max_age_hours`, `reference_time`, `require_timestamps` | The newest time is recent enough. See [Freshness](#freshness). |
| `SchemaCheck` | `schema`, `lazy=True` | The rows fit a Pandera schema. `lazy` reports every problem and not only the first. |
| `CustomSQLCheck` | `name_`, `sql`, `expected=True`, `allow_threshold` | Your SQL says so. See below. |

`CustomSQLCheck` runs your query on the rows, in a table called `data`. The query returns one true or false for each row:

```python
CustomSQLCheck(
    name_="paid_orders_have_a_date", sql="SELECT status <> 'paid' OR paid_at IS NOT NULL FROM data"
)
```

`@phlo.quality.pandera` has more options than `rules`. The [Python API](python-api.md#phloqualitypandera) lists them.

### Compare two tables

These check the decorator's table, the *target*, against a `source_table`. They run on the project's query engine, and read the source for the same days as the target.

| Check | What it compares | Options of its own |
| --- | --- | --- |
| `ReconciliationCheck` | The number of rows. | `check_type`: `rowcount_parity` for the same number, `rowcount_gte` for at least as many. |
| `KeyParityCheck` | Which keys exist, so it also finds a lost row that a double row hides. | `key_columns` |
| `AggregateConsistencyCheck` | One total. | `aggregate_column` in the target, `source_expression` such as `SUM(price)`, `group_by` |
| `MultiAggregateConsistencyCheck` | Several totals in one query. | `aggregates`, a list of `AggregateSpec(name, expression, target_column)`, and `group_by` |
| `ChecksumReconciliationCheck` | Every value, row by row. | `key_columns`, `columns`, `float_precision`, and `sample` or `limit` for big tables |

They share these options:

| Option | Default | Meaning |
| --- | --- | --- |
| `source_table` | required | The table to compare with. |
| `partition_column` | `_phlo_partition_date` | The column that holds the day. |
| `tolerance` | `0.0` | How much may differ, as a share: `0.05` is 5%. |
| `absolute_tolerance` | none | How much may differ, as a number. `KeyParityCheck` does not have it. |
| `where_clause` | none | Only source rows that match this SQL condition. `ChecksumReconciliationCheck` does not have it. |

Know this too:

- Without `group_by`, the column in the target is added up and compared with one total.
- With `group_by`, a group that only one of the tables has is a difference.
- `ChecksumReconciliationCheck` reads the columns that it compares into memory. Without `columns` it compares all of them, except the ones that a load adds, such as `_phlo_run_id`.
- If the source has no column for the day, set `partition_column=""` to read all of it, or `full_table=True` on the decorator to read all of both.

## Freshness

A freshness check compares the newest time in a column with now. Exactly the limit still passes.

| Option of `FreshnessCheck` | Default | Meaning |
| --- | --- | --- |
| `timestamp_column` | required | The column with the time. |
| `max_age_hours` | required | The oldest that the newest row may be. |
| `reference_time` | now | Compare with this time instead, to check an old load. |
| `require_timestamps` | `False` | Fail when the column holds no time at all, or there are no rows. |

Times without a zone count as UTC.

It has limits:

- One new row is enough to pass, even if the rest is missing. Add a `CountCheck`.
- A time in the future passes. Add a `RangeCheck` or a rule of your own.
- It looks at the data. Dagster's `freshness_hours` looks at when the table was last loaded, which is something else.

### SLA data freshness

An *SLA* is a promise about a table. If you already declare one, you can check it instead of repeating the number:

```python
import phlo
from phlo_pandera import NullCheck

promise = phlo.SLA(freshness_hours=24, freshness_column="ordered_at")


@phlo.quality.pandera(table="raw.orders", checks=[NullCheck(columns=["order_id"])], sla=promise)
def orders_quality() -> None: ...
```

- `freshness_column` turns the promise into a check. Without it, the SLA is only information.
- `freshness_reference_time` compares with another time than now. It must have a time zone.
- Here, a column without any time fails.
- `@phlo.contract` and `@phlo.publish` also take an SLA, but only write it down. Give the same SLA to the quality decorator to check it.
- If you also list a `FreshnessCheck` for the same column with another limit, Phlo refuses both.

The [IoT example](../../examples/lakehouses/iot-telemetry/README.md#check-event-time-freshness-locally) runs this on your computer.

## What happens when a check fails

| Setting | A failure |
| --- | --- |
| `blocking=True` (the default) | Fails the run, and later steps do not start. |
| `blocking=False` | Is a warning. The run goes on, and a staged table is still published. |
| `warn_threshold=0.1`, on `@phlo.quality.pandera` | Is a warning while at most 10% of the rows are bad. A failure that is not about single rows, such as a missing column, still fails the run. |
| A schema passed to `@phlo.ingest.dlt` | Fails the run before the write. |

These checks run after the rows are written. To keep bad rows from your readers, turn on [write, audit, publish](../concepts/write-audit-publish.md).

Every result is kept with the run: `uv run phlo logs --run RUN_ID` shows it, and so do Observatory and Dagster. A result says whether the check passed, the number it measured, and a message if it failed.

The [failure lab](../../examples/lakehouses/wap-failure-lab/README.md#dataset-constraint-demonstration) is a project whose checks fail on purpose.

## Write your own

A package can add checks of its own, or run the rules above with another tool than Pandera. See [Plugin API](plugin-api.md#quality).
