# Freshness and service levels

A table that is right but three days old can do as much harm as a wrong one, because it looks fine. So agree on how old data may be, let a program check it, and tell people what they can count on.

![The last load was at 06:00. Until 12:00 the table is fine. From 6 hours it is late and Phlo warns. After 24 hours it is too old and the check fails.](../images/freshness.svg)

## Two ways to be late

- **The load did not run**, so nothing was written for a while.
- **The load ran, but found nothing new.** The source had stopped, and every run was green.

Check for both. The first looks at when the table was last written. The second looks at the newest date inside it.

## An example from the shop

The shop in the [course](../learn/index.md) loads its orders every morning at 06:00. It wants a warning after 26 hours and a failure after 48. One Tuesday the load does not work:

| When | Age of the table | What happens |
| --- | --- | --- |
| Monday 06:00 | 0 hours | The table has everything up to Sunday |
| Tuesday 06:00 | 24 hours | The load fails. Sunday is still the last day. |
| Tuesday 08:00 | 26 hours | A warning, before most people look |
| Wednesday 06:00 | 48 hours | A failure. Two days are missing. |

Without the check, the report on Tuesday looks the same as on Monday. The totals are right, for Sunday.

The other way to be late happened to the same shop. A phone without a signal sent an order two days after it was made. The load ran on time every night and the table was fresh, and still a sale was missing. [Late data](late-data.md) is about that one.

## How Phlo does it

For the first, you often need to do nothing. Phlo knows when a table is due, because it has a [schedule](assets-partitions-and-schedules.md#schedules). If the table is not loaded two hours after that time, it is late. `late_after_hours` under [`schedules`](../reference/configuration.md#schedules) changes the two hours.

For a table without a schedule, or with a limit of its own, set `freshness_hours`. The numbers are hours until a warning and hours until a failure:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    validation_schema=OrdersSchema,
    cron="0 6 * * *",
    freshness_hours=(26, 48),
)
def orders(partition_date: str): ...
```

This load runs once a day. So it warns after 26 hours: a day, and two hours for a slow morning. Do not set it to exactly 24. Then it warns every time a load takes a minute longer than yesterday.

A model has no decorator to put this on. Name its table in a file under `workflows/` instead, with the hours until it is late:

```python
@phlo.observe(table="gold.daily_sales", freshness_hours=26)
def daily_sales_are_recent(): ...
```

You can also set the hours without any code. In Observatory, open the table. Beside **Is it up to date?**, select **Say when it's late**, or the pencil if it already has a limit. Phlo saves the number of hours in your project, in the table's file in `descriptions/`:

```yaml
table: gold.daily_sales
freshness_hours: 26
```

This limit wins over all the others. It applies right away, except on Dagster's own web pages. They show the old limit until Dagster restarts. If you remove the limit, Phlo uses the one from the code again. If you [require a review](../guides/change-a-model.md#require-a-review), a new limit waits for a review.

For the second, add a rule on a time in the data:

```python
from phlo.quality_rules import freshness


@phlo.quality.rules(table="raw.orders", rules=[freshness("ordered_at", hours=26)])
def orders_are_recent():
    return None
```

`phlo status` shows how fresh every table is, each by its own limit, and `phlo status --stale` shows only the tables that failed, were never loaded or are too old. A table with neither a schedule nor `freshness_hours` is never too old. With [alerts](../guides/send-alerts.md) on, you get a message at the warning and another when the table is late.

## Promise something

Three terms, from the people who run web services:

| Term | Means | Example |
| --- | --- | --- |
| SLI, an indicator | What you measure | The age of `orders` at 08:00 |
| SLO, an objective | What you aim for | Under 26 hours on 99 days out of 100 |
| SLA, an agreement | What you promise others | "Orders are complete by 08:00 on working days" |

Write the promise next to the table with `sla=SLA(freshness_hours=26)` in a [contract](../guides/govern-a-dataset.md), so that people see it when they look the table up.

Promise less than you usually reach. And ask what happens when you miss it. If the answer is "nothing", you can be more relaxed. If the answer is "the lorries do not leave", you also need a plan for that morning.

## The chain counts

A report is as fresh as the oldest table it uses. If orders load at 06:00 and prices at 09:00, the report is not ready at 07:00. The simplest cure is to build the report when its tables are ready, and not at a time of day. See [Orchestration](orchestration.md).

## Related

- [Data quality](data-quality.md)
- [Late data](late-data.md)
- [Observability](observability.md)
