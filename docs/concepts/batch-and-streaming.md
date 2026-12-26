# Batch and streaming

Things happen all the time: someone orders, a sensor measures. The question is how soon you need each event in your table. That decides whether you load in batches or as a stream.

![The same events loaded three ways. Batch loads them all once. Micro-batch loads them in three groups. Streaming handles each event by itself, in a program that never stops.](../images/batch-and-streaming.svg)

## Three ways to load

- **Batch.** Collect everything for a while, such as a day, and load it in one go. It is simple, and when a load fails you run it again.
- **Micro-batch.** The same, but every few minutes. Most needs for fresh data are met by this.
- **Streaming.** A program runs all the time and handles each event when it arrives. Data is seconds old. But the program must never stop for long, it has to remember exactly where it was, and an event that arrives late must still be counted in the right place.

## How fresh is fresh enough

Ask what someone would do with newer data. A sales report read every morning gains nothing from data that is five seconds old. Stopping a stolen card does.

Fresher costs more: more loads, more small files, and more hours in which something can break. So start with a day, and go faster when somebody can say what they would do with it.

## An example from the shop

The shop in the [course](../learn/index.md) gets about 20 orders a day.

| | Loads a day | Loads that find an order | How old the data gets |
| --- | --- | --- | --- |
| Once a night | 1 | 1 | A day |
| Every ten minutes | 144 | At most 20 | Ten minutes |
| As a stream | A program that never stops | | Seconds |

The owner looks at the numbers each morning. For that, one load at 06:00 is as good as a stream, and there is one moment a day at which it can go wrong.

Now the shop starts to pack orders on the same day, and the packers need a list. That is a reason to load more often, because somebody does something else when the data is newer. Load `orders` every ten minutes for them, and leave the products and the report as they are. You choose for each table, not for the whole project.

## How Phlo does it

Phlo is made for batch and micro-batch.

**Batch** is the default. With `cron="0 6 * * *"`, a load runs every day at 06:00 and fetches the day before, which is complete by then. That slice is called a [partition](assets-partitions-and-schedules.md).

**Micro-batch** is a load without days that asks for what is new since last time:

```python
import dlt
import phlo


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    group="shop",
    validation_schema=OrdersSchema,
    partitioned=False,
    allow_empty=True,
    cron="*/10 * * * *",
)
def orders():
    @dlt.resource(name="orders")
    def new_orders(last=dlt.sources.incremental("order_id")):
        yield fetch_orders(after=last.last_value)

    return new_orders
```

This runs every ten minutes. `last.last_value` is the highest `order_id` that the run before it stored, and is empty the first time. `allow_empty=True` says that ten minutes without an order are fine. You write `fetch_orders` for your own source.

**When a file arrives:** `watch=300` on a [file source](../guides/load-files.md) looks every 300 seconds, and loads the files that changed.

For events in Apache Kafka, the package `phlo-kafka` [reads messages in small batches](../guides/load-from-kafka.md) and remembers its place. It is a [preview](../reference/packages.md#load-data), so try it well before you depend on it.

## Many small files

Each load writes at least one file. A load every ten minutes makes 144 a day, and thousands of small files make queries slow. If you load often, [compact the table](../guides/maintain-a-table.md) regularly. [Partitioning and small files](partitioning-and-small-files.md) explains why.

## Further reading

*Designing Data-Intensive Applications* by Martin Kleppmann and Chris Riccomini goes deep into streams, and into what happens when a program stops halfway.

## Related

- [Late data](late-data.md)
- [Freshness and service levels](freshness-and-service-levels.md)
- [Write a load in Python](../guides/ingest-data.md) to write a load and give it a schedule
