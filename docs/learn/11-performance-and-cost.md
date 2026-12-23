# Performance and cost

When a load is slow, it is tempting to start changing settings. Measure first. Most of the time goes into one step, and changing the others makes no difference.

Make sure the data is right before you make it fast. Do not remove a check to save time.

## Find the slow part

```bash
uv run phlo logs --run last
```

Look at the time next to each stage:

| Slow stage | What helps |
| --- | --- |
| `extract` | You ask the source for too much, or it is slow. Fetch only the day you need. |
| `validate` | A check of your own does too much work. |
| `write` | Many small files, or a very large table. |
| A dbt model | The query. Read less data in it. |

Then see whether it was always like this:

```bash
uv run phlo metrics asset dlt_events
```

## Load less

The best way to be fast is to do less. If you fetch everything every night, fetch only what is new. See [Load records by when they changed](../guides/data-intervals.md).

## Load several days at once

A backfill loads one day after another. It can do more at the same time:

```bash
uv run phlo backfill dlt_events --start-date 2025-01-01 --end-date 2025-01-14 --parallel 4
```

Raise the number slowly. If the source starts to answer with errors, you are asking too much. `--delay` waits between days.

## Read less in a query

Trino is quick because it skips what you do not ask for. So name the columns you need instead of `*`, and give a date:

```sql
SELECT event_id, value
FROM iceberg.raw.events
WHERE _phlo_partition_date = '2025-01-15';
```

Phlo adds the column `_phlo_partition_date` to each table that is loaded by day.

## Tidy up the files

![Many small files stand for two thousand. Compaction turns them into three large ones with the same rows.](../images/compact-small-files.svg)

Every run adds files. After a few months, a table can consist of thousands of small ones, and opening them takes longer than reading them. See how your tables look:

```bash
uv run phlo operations maintenance inventory
```

If a table has many files and few megabytes, *compact* it: rewrite many small files into a few large ones. [Maintain a table](../guides/maintain-a-table.md) shows how. The data stays the same.

## Measure again

Change one thing. Load the same day again and compare the time. If it did not help, undo it.

## What it costs

On your own machine, Phlo costs nothing but disk space. In the cloud you pay for storage and for each hour a server runs, and some sources charge for each request. Old versions of a table take up space too. [Retain data](../guides/retain-data.md) shows how to delete what you no longer need.

Your own time also counts. A load that takes ten minutes at night and never fails is fine as it is.

## More about the idea

[Partitioning and small files](../concepts/partitioning-and-small-files.md), [How a query runs](../concepts/how-a-query-runs.md) and [Rows and columns](../concepts/rows-and-columns.md).

## Next

[Extending Phlo](12-extending-phlo.md) is about adding what is missing.
