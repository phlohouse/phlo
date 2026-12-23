# Freshness and service levels

A table that is right but three days old can do as much harm as a wrong one, because it looks fine. So agree on how old data may be, let a program check it, and tell people what they can count on.

![The last load was at 06:00. Until 12:00 the table is fine. From 6 hours it is late and Phlo warns. After 24 hours it is too old and the check fails.](../images/freshness.svg)

## Two ways to be late

- **The load did not run**, so nothing was written for a while.
- **The load ran, but found nothing new.** The source had stopped, and every run was green.

Check for both. The first looks at when the table was last written. The second looks at the newest date inside it.

## How Phlo does it

For the first, set `freshness_hours`. The numbers are hours until a warning and hours until a failure:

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

For the second, add a rule on a time in the data:

```python
from phlo.quality_rules import freshness


@phlo.quality.rules(table="raw.orders", rules=[freshness("ordered_at", hours=26)])
def orders_are_recent():
    return None
```

`phlo status` shows how fresh every table is. With [alerts](../guides/send-alerts.md) on, a late table sends you a message.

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
