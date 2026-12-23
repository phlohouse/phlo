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

- [How a query runs](how-a-query-runs.md)
- [Performance and cost](../learn/11-performance-and-cost.md) to find what is slow before you change anything
