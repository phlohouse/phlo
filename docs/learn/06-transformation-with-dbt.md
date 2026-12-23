# Transformation with dbt

The data you load is shaped by where it came from. People need something else: fewer columns, clear names, totals, two tables joined. Making that is called transformation. In Phlo you do it with SQL, using a tool called dbt.

## Why not do it while loading?

You could change the rows in Python before you store them. But when you later find out that you threw away something you need, it is gone.

So keep the loaded table as it came, and build new tables from it. If you made a mistake, fix the SQL and build again. The original is still there.

People often give these stages names:

| Name | What it holds |
| --- | --- |
| Bronze (or raw) | Data as it came |
| Silver | Cleaned: right types, no doubles, clear names |
| Gold | Ready to use: totals, joined tables |

They are only names. Use as many stages as you need.

![The same orders in three tables. Bronze has a repeated row, a test order and mixed spelling. Silver has two clean orders. Gold has one row for 15 January, with two orders and revenue of 55.00.](../images/bronze-silver-gold.svg)

## A model is a query with a name

In dbt, a *model* is a file with a `SELECT` in it. dbt runs the query and saves the result as a table with the file's name.

This one is `event_summary.sql`:

```sql
{{ config(materialized='table') }}

select
    event_id,
    name,
    cast(value as integer) as value
from {{ source('raw', 'events') }}
where value is not null
```

The parts in double braces are dbt's. `config(...)` says to save the result as a table. `source('raw', 'events')` stands for the table `raw.events`. By writing it this way, instead of the plain name, you tell dbt that this model depends on that table.

## Try it

Follow [Transform with dbt](../guides/transform-with-dbt.md). It adds this model to your project in seven short steps, with two tests. Then come back here.

Now open Dagster, select **Assets** and then the graph. You see two boxes with an arrow between them: `dlt_events` and `event_summary`. Dagster knows that the second needs the first.

Build both, in the right order, with one command. The plus sign means "and everything it depends on":

```bash
uv run phlo materialize --select "+event_summary" --partition 2025-01-15
```

## Tests

A dbt test is a check on a finished table. In the guide you added two for `event_id`: it is never empty (`not_null`) and never appears twice (`unique`). They run each time the model is built, and Dagster shows the result under **Checks**.

## If something goes wrong

| You see | Do this |
| --- | --- |
| The model is not in Dagster | `uv run phlo dbt compile`, then restart `dagster-code`. |
| There is no arrow between the two | Check `phlo_asset_key` in `sources.yml`. |
| A test fails | Look at the rows with a query. Is the data wrong, or the test? |
| The table changed but Dagster shows no run | You used `phlo dbt run`. Use `phlo materialize`. |

## More about the idea

[Bronze, silver and gold](../concepts/bronze-silver-and-gold.md), [Star schemas](../concepts/star-schemas.md) and [Slowly changing dimensions](../concepts/slowly-changing-dimensions.md).

## Next

[Quality with Pandera](07-quality-with-pandera.md) checks data earlier, before it is stored.
