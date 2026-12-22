# Add quality checks

Phlo can check data at two moments: while a batch is still in memory, before anything is written, and after the write, by querying the table. This guide adds both to the `dlt_events` asset from [Build your first pipeline](../getting-started/first-pipeline.md), then makes each one fail so that you know what failure looks like.

| You want to | Use | Runs |
| --- | --- | --- |
| Limit the values in one column | A `pa.Field` constraint on the schema | Before the write |
| Compare rows, or apply your own Python | A function in `quality_checks` | Before the write |
| Check the stored table | `@phlo.quality.rules` | After the write |
| Check a dbt model | A dbt test. See [Transform with dbt](transform-with-dbt.md#4-add-a-dbt-test) | After the model is built |

## 1. Constrain the columns

Open `workflows/schemas/csv.py` and add constraints to the fields:

```python
from __future__ import annotations

import pandera.pandas as pa


class EventsSchema(pa.DataFrameModel):
    """CSV demo event records."""

    event_id: str
    id: int
    name: str = pa.Field(isin=["alpha", "beta"])
    value: int = pa.Field(ge=0)
```

`isin` limits `name` to known values and `ge=0` refuses a negative `value`. Columns refuse nulls unless you write `pa.Field(nullable=True)`.

## 2. Check the batch as a whole

A rule that needs several rows, or your own logic, is a function. It receives the batch as a pandas DataFrame and returns `None` to pass or a message to fail. In `workflows/ingestion/csv/events.py`:

```python
def total_is_plausible(frame: pd.DataFrame) -> str | None:
    total = int(frame["value"].sum())
    if total > 1000:
        return f"total value {total} is implausibly high"
    return None


@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
    freshness_hours=(1, 24),
    quality_checks=[total_is_plausible],
)
def csv_events(partition_date: str) -> object: ...  # unchanged
```

The check appears in Dagster as `quality_total_is_plausible`.

## 3. Check the stored table

Rules query the table after the write. Create `workflows/quality/events.py`:

```python
import phlo
from phlo.quality_rules import accepted_values, not_null, unique


@phlo.quality.rules(
    table="raw.events",
    rules=[
        not_null("event_id"),
        unique("event_id"),
        accepted_values("name", ["alpha", "beta"]),
    ],
    blocking=False,
)
def events_quality():
    return None
```

The function only gives the check its name, so its body stays empty. Phlo finds the asset that writes `raw.events` and runs the rules with it. On a partitioned asset they read the partition that was just loaded; pass `full_table=True` to read every row.

| Rule | Passes when |
| --- | --- |
| `not_null("column")` | No value is null. |
| `unique("column")` | No value appears twice. |
| `accepted_values("column", [...])` | Every value is in the list. |
| `range_between("column", min_value=0, max_value=10)` | Every value is within the bounds, which are included. |
| `freshness("column", hours=24)` | The newest timestamp is recent enough. |

[Quality checks](../reference/quality-checks.md) lists every rule, including checks that compare two tables.

## 4. Run them

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo logs --run RUN_ID
```

`phlo materialize` prints the run id. The run's log has a line for each check:

```text
├─ validate  ok
│  ├─ check  pandera_contract passed
│  └─ check  quality_total_is_plausible passed
├─ write  merge into raw.events  ok
├─ check  events_quality passed
```

## 5. Watch one fail

Add a bad row to `data/events.csv`:

```text
3,gamma,-5
```

Run the partition again. The run stops before the write, so the table keeps its good rows:

```text
dlt_events  failed
├─ validate  failed
│  └─ error PanderaContractValidationError: Pandera contract validation failed: ...
Cause  PanderaContractValidationError: ... (not retried: the same input fails the same way on every attempt)
       during validate
       did not run: write
```

Remove the row before you continue. In Dagster at `http://localhost:10006`, the **Checks** pane of `dlt_events` keeps the history of every check.

## Choose whether a failure stops the run

| Checks | Stop on failure | Warn and continue |
| --- | --- | --- |
| Schema and `quality_checks` | `strict_validation=True` on the decorator (the default) | `strict_validation=False` |
| `@phlo.quality.rules` | `blocking=True` (the default) | `blocking=False` |

Block when a consumer would be wrong to use the data, and warn when a person should look. A blocking rule on the stored table fails after the rows are written. To keep such rows out of the published table as well, use [write-audit-publish](../concepts/write-audit-publish.md), which publishes a run only once its checks pass.

## Related

- [Ingest data](ingest-data.md) for the asset these checks belong to.
- [Quality checks](../reference/quality-checks.md) for every check class and parameter.
- [Send alerts](send-alerts.md) to hear about a failed check.
