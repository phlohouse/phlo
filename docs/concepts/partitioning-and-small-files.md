# Partitioning and small files

The quickest way to read a file is not to read it. When a query asks for one day, a good layout lets the query engine skip the files of every other day. A bad layout makes it open thousands of tiny files.

![A query for 15 January reads the three files of that day. The files of the other days are skipped.](../images/partition-pruning.svg)

## Two meanings of partition

| Word | Means | You set it with |
| --- | --- | --- |
| Partition of an **asset** | The slice that one run loads, usually a day | `--partition 2025-01-15` |
| Partition of a **table** | How rows are grouped into files | `partition_spec` |

They often match, but they do not have to. This page is about the second. For the first, see [Assets, partitions, and schedules](assets-partitions-and-schedules.md).

## Skipping files without partitions

The table format keeps the lowest and highest value of each column for every file. If a file holds only 15 January, a query for 16 January does not open it. A load that runs once a day writes files that hold one day each, so this works without any setting.

Phlo adds the column `_phlo_partition_date` to tables that are loaded by day. Use it, or your own date column, in the `WHERE` of a large query.

## An example from the shop

The shop in the [Learn course](../learn/index.md) loads its payments once a day. After three weeks `raw.payments` has 360 rows in 19 files. Put `explain analyze` in front of a query to see how much of it is read:

```bash
uv run phlo duckdb query "explain analyze select sum(amount) from raw.payments"
uv run phlo duckdb query "explain analyze select sum(amount) from raw.payments where _phlo_partition_date = '2025-03-10'"
```

| Query | Files read | Data read |
| --- | --- | --- |
| All days | 19 | 35.1 kB |
| Only 10 March | 1 | 2.7 kB |

The second query skipped 18 files, and nobody set up any partitions. At this size you do not notice it. With a million times the data, it is the difference between 35 GB and 3 GB.

The same table shows the other problem too. Its 19 files hold 63 kB, so about 3 kB each. A year of this gives 365 tiny files, which is still fine for a small shop. A load every ten minutes makes that many in less than three days, and then you need the last part of this page.

## When to partition a table

For most tables, do nothing. Consider it when a table is large, tens of gigabytes or more, and nearly every query filters on the same date.

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    group="web",
    validation_schema=EventsSchema,
    partition_spec=[("event_time", "day")],
)
def events(partition_date: str): ...
```

This keeps the rows of each day in their own files. It applies when Phlo creates the table.

Do not partition by something with many values, such as a customer number. You would get a file per customer, and that is the problem below.

## Small files

![Forty-eight small squares stand for two thousand small files. Compaction turns them into three large ones with the same rows.](../images/compact-small-files.svg)

Every load adds files. Opening a file takes about as long as reading a few megabytes from it, so a table of many tiny files is slow although it holds little.

See how your tables look, then rewrite the small files into larger ones. The rows stay the same:

```bash
uv run phlo operations maintenance inventory
```

[Maintain a table](../guides/maintain-a-table.md) has the steps for compacting one.

## Related

- [How a query runs](how-a-query-runs.md) to find what is slow before you change anything
