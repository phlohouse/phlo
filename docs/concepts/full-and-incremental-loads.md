# Full and incremental loads

The first time, you copy everything. The next night you have a choice: copy everything again, or only what changed. This page helps you choose.

![A full load copies every block each night. An incremental load copies only the newest block. A change feed sends each insert, update and delete.](../images/full-and-incremental-loads.svg)

## Full load

Copy the whole table each time. It is the simplest, and it is always right: a row that was deleted at the source is gone in your copy too.

Use it as long as it is quick enough. A list of 5,000 products needs nothing better.

## Incremental load

Copy only what is new since last time. You need something in the data that tells you what is new: a date, a number that goes up, or a time of last change.

It is quick, and it has two weak spots:

- **It does not see deletes.** A row that disappears from the source stays in your table.
- **It misses changes without a mark.** If someone corrects an order and the source does not update its time of change, you never see it.

A full load once a week, or a [longer look back](late-data.md), repairs most of that.

## Change feed (CDC)

Databases keep a log of every change they make. *Change data capture* reads that log, so you get each insert, update and delete in order, without a query on the source's tables. It is the most complete and the most work: the source's administrator has to turn it on, and a program has to keep reading.

## An example from the shop

The shop in the [Learn course](../learn/index.md) has three tables that need three different answers.

**Products: a full load.** There are 8 rows. Copying them all every night takes less than a second, and a product that is taken off the list disappears from the copy too.

**Orders: only what changed that day.** This is what each night's load of `raw.orders` brings in:

```text
changed_on  rows  of which placed on an earlier day
2025-03-05  19    1
2025-03-06  20    2
2025-03-07  16    2
2025-03-08  17    4
2025-03-09  20    4
```

The last column is why the load asks what *changed*, and not what was *placed*. On 9 March, four older orders were sent back to the shop. A load that reads only new orders would never see that, and they would count as sold for ever.

After the first week there are 136 orders, and the load reads 20 of them. After a year there are about 7,000, and it still reads 20. A full load would read all 7,000 every night to find the same 20.

**Customers: only what changed, and keep the old row.** When Ada moves house, the shop overwrites her address. The load adds a row and leaves the old one. [Slowly changing dimensions](slowly-changing-dimensions.md) shows what that is good for.

[Load the shop's data](../learn/load-the-shop.md) builds all three.

## How Phlo does it

| You want | Set | Works with |
| --- | --- | --- |
| Full load, old rows gone | `merge_strategy="replace"`, `partitioned=False` | dlt |
| One day at a time | Nothing. Your function gets `partition_date`. | dlt |
| What changed between two times | [`interval_column`](../guides/data-intervals.md) | dlt |
| Rows with a higher number than last time | [`dlt.sources.incremental`](../guides/control-how-rows-are-written.md#read-only-new-rows) | dlt |
| Rows from a database with a newer time | `mode="incremental"` and `update_key` | Sling |
| Compare a full copy, and write only the differences | [`change_tracking`](../guides/control-how-rows-are-written.md#write-only-what-changed) | dlt and Sling, on DuckLake |

`change_tracking` with `soft_delete` also notices rows that disappeared, and marks them with the time instead of removing them.

Phlo does not read a database's change log itself. [Airbyte](../guides/sync-airbyte-connections.md) and [Fivetran](../guides/sync-fivetran-connections.md) do that for many databases, and Phlo can start their syncs and use the tables they fill.

## How to choose

1. Is a full load quick enough, and does the source allow it? Use it.
2. Does the data have a date that never changes, such as events? Load one day at a time.
3. Do records change after they are made? Load by time of last change.
4. Do you need every step in between, or deletes at once? Use a change feed.

## Related

- [Retries without duplicates](retries-without-duplicates.md)
- [Slowly changing dimensions](slowly-changing-dimensions.md) to keep the old values as well
- [Control how rows are written](../guides/control-how-rows-are-written.md)
