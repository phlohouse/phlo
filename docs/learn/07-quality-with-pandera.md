# Quality with Pandera

A run can finish without an error and still give you wrong data. The code did what it was told, but the source sent an empty id, a negative price or the same order twice. A quality check looks at the data itself.

## Say what you expect

You cannot check data until you say what is right. Start with what would hurt most if it were wrong:

- Every order has a number, and no number appears twice.
- An amount is never below zero.
- A status is one of `open`, `paid` or `cancelled`.
- The newest order is less than a day old.

A few checks like these are better than a long list that nobody reads.

## Two places to check

**Before the rows are stored.** You describe the columns and their allowed values in a *schema*, using a tool called Pandera. If a row does not fit, nothing is written.

**After the rows are stored.** A *rule* queries the table. Some things only show up here, such as an id that was already in the table.

![Rows are checked before the write, for columns, types and allowed values. They are checked again after it, for doubles, gaps and freshness. A failure stops the run, sets bad rows aside or only warns.](../images/where-checks-run.svg)

## Stop, or warn?

When a check fails, the run can stop, or it can finish and leave a warning. Ask what people should do with the data in that case:

- If nobody should use it, stop. This is the default, and it is called *blocking*.
- If it is odd but still useful, warn. An example is fewer orders than usual on a holiday.

## Try it

First, check the rows before they are stored. The schema in `workflows/schemas/csv.py` already says which columns there are. Now say what may be in them:

```python
class EventsSchema(pa.DataFrameModel):
    """CSV demo event records."""

    event_id: str
    id: int
    name: str = pa.Field(isin=["alpha", "beta"])
    value: int = pa.Field(ge=0)
```

`isin` allows only these two names, and `ge=0` means greater than or equal to zero.

Then check the table afterwards. Save this as `workflows/quality/events.py`:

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

Load the change and run the asset:

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo logs --run last
```

The run lists `pandera_contract` under `validate`, before the write, and `events_quality` after it. In Dagster at `http://localhost:10006`, open `dlt_events` and select **Checks** to see the same results.

Now add the row `3,gamma,-5` to `data/events.csv` and run the asset again. This time it fails, and `phlo why last-failed` names the two rules that the row broke and confirms that the table did not change. Remove the row before you go on.

## If something goes wrong

| You see | Do this |
| --- | --- |
| A check does not appear in Dagster | Restart `dagster-code` after you add it. |
| A check fails on data that is fine | The rule is too strict. Change the rule, not the data. |
| Bad rows got into the table | The rule runs after the write. Put it in the schema too, or use [write-audit-publish](../concepts/write-audit-publish.md). |

## More about the idea

[Data quality](../concepts/data-quality.md) and [Write, audit, and publish](../concepts/write-audit-publish.md).

## Next

[Schema evolution and contracts](08-schema-evolution-and-contracts.md) is about changing the columns themselves. [Add quality checks](../guides/add-quality-checks.md) shows every kind of check.
