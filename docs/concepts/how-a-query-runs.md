# How a query runs

You ask a question in SQL. You do not say how to find the answer, and the query engine decides that for you. If you know roughly what it does, you can tell why one query takes a second and another takes ten minutes.

![A query goes to a coordinator, which makes a plan and picks files. Three workers each read some of the files and add up their part.](../images/how-a-query-runs.svg)

## The steps

1. **Plan.** The engine reads your SQL, asks the catalogue where the tables are, and decides on an order of work.
2. **Skip.** It leaves out files that cannot contain matching rows, and columns you did not ask for.
3. **Read in parallel.** Several workers each take some of the files.
4. **Combine.** For a sum, each worker adds up its own part, and the parts are added together. For a join, rows with the same key have to come together, which is often the slowest step.
5. **Return** the rows.

## Compute and storage are separate

In a lakehouse, the query engine and the files are two different things. You can give the engine more memory without moving data, or store ten times the data without a bigger engine. You can also use two engines on the same tables.

## How Phlo does it

A lake uses Trino, made for many users and data that does not fit in one machine's memory. In Phlo's default setup it is a single container on your machine, which does the work of coordinator and worker.

A puddle and a pond use DuckDB, which runs inside the program that asks. It has no server to start, and on one machine it is often faster than Trino for small and medium data.

`phlo query` asks whichever engine your project uses:

```bash
uv run phlo query "SELECT name, count(*) FROM raw.events GROUP BY name"
```

## See the plan

Put `EXPLAIN` in front of a query to see what the engine intends to do. On a lake:

```bash
uv run phlo trino query "EXPLAIN SELECT name FROM iceberg.raw.events WHERE value > 10"
```

Read it from the bottom up. The line that starts with `TableScan` or `ScanFilter` is where files are read. If your filter is on that line, the engine can skip files.

On a puddle or a pond, `explain analyze` runs the query and shows what it really did. This asks the shop in the [Learn course](../learn/index.md) for the payments of one day:

```bash
uv run phlo duckdb query "explain analyze select sum(amount) from raw.payments where _phlo_partition_date = '2025-03-10'"
```

These are the lines that matter:

```text
Data Read:  2.7 kB
Ungrouped Aggregate      1 row
Projection              20 rows
Table Scan              20 rows
  Projections: amount
  Filters: _phlo_partition_date = '2025-03-10'
  Total Files Read: 1
```

From the bottom up: it opened one of the table's 19 files, took one column of it, found 20 payments and added them up. Take the `where` away, and `Total Files Read` says 19 and `Data Read` says 35.1 kB. When a query is slow, look at these two lines first.

## What makes a query quick

- Name the columns you need.
- Filter on a date.
- Filter before you join.
- If you ask the same heavy question often, [save the answer as a table](bronze-silver-and-gold.md) instead.

## Related

- [Rows and columns](rows-and-columns.md)
- [Partitioning and small files](partitioning-and-small-files.md)
