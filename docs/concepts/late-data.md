# Late data

Every event has two times: when it happened and when it reached you. They are often minutes apart, and sometimes days. A phone without a signal, a shop that sends its sales the next morning, a payment that is confirmed after a weekend: all of these arrive late.

![Order 104 is made at 22:30 on 14 January and arrives at 08:00 the next day. A run that reads only 15 January misses it. A run that also reads the two hours before finds it.](../images/late-data.svg)

## An example from the shop

On Monday 17 March, a customer of the shop in the [Learn course](../learn/index.md) orders a kettle for 42.00 on a phone without a signal. The phone sends the order on Wednesday:

```text
order_id  ordered_at           updated_at
7799      2025-03-17T16:20:00  2025-03-19T09:05:00
```

Three loads look for it in three ways:

| The load for 19 March asks for | Does it find the order? | The revenue of 17 March |
| --- | --- | --- |
| Orders *placed* on the 19th | No, and no later load will | 42.00 too low, for ever |
| Orders *changed* on the 19th | Yes | Goes up by 42.00 |
| Orders placed in the last three days | Yes | Goes up by 42.00 |

The first kind ran every night without an error. The shop noticed only because a payment arrived for an order that had no items.

With the other two, a number that people have already seen changes. That is right, and it is why a report should say that the last few days are not final.

[When the data goes wrong](../learn/when-the-data-goes-wrong.md#3-an-order-that-arrives-two-days-late) lets you find and repair it.

## Which time to use

- **When it happened** is what people mean. "Sales on 14 January" should include the order made at 22:30, whenever it arrived.
- **When it arrived** tells you what is new since the last load.

So store both. Report by the first, and load by the second. Phlo adds `_phlo_ingested_at`, the time a row arrived, to every row it loads with dlt.

## How to catch it

The run for 14 January was right when it finished, and wrong the next morning. There are three ways to deal with that:

1. **Look back a little.** Each run also reads the last hours of the day before. This catches nearly everything, and costs a few rows read twice.
2. **Load recent days again.** Once a night, or once a week, repeat the last few days.
3. **Load by time of change.** Ask the source what changed since last time, whatever day it belongs to. The source has to support it.

All three load some rows twice. That is harmless as long as [rows are matched on a key](retries-without-duplicates.md).

## How Phlo does it

If your source has a time of last change, name it and say how far to look back:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    validation_schema=OrdersSchema,
    interval_column="updated_at",
    interval_lookback=timedelta(hours=2),
)
def orders(data_interval: DataInterval): ...
```

[Load records by when they changed](../guides/data-intervals.md) builds this example, and lets you watch a late order being picked up.

To load recent days again:

```bash
uv run phlo backfill dlt_orders --start-date 2025-01-08 --end-date 2025-01-14
```

## How far to look back

Look at your own data. Compare the two times for the last month, and choose a time that covers almost all rows. For the few that are later still, a weekly backfill is cheaper than a long look back on every run.

Tell people too. "Yesterday's number can still go up a little until noon" prevents a lot of questions.

## Days and time zones

A day in London starts at a different moment from a day in New York. Decide whose day you mean, store times in UTC, and convert at the end. In Phlo, loads by interval use Europe/London days unless you change that, and schedules are in UTC.

## Related

- [Full and incremental loads](full-and-incremental-loads.md)
- [Batch and streaming](batch-and-streaming.md)
