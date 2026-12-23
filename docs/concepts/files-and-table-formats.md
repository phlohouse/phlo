# Files and table formats

Your rows are in files. A table format is what turns a pile of files into a table: it writes down which files belong to the table now, which belonged to it before, and what the columns are.

![A catalogue points at version 3 of raw.orders. Version 1 uses file A, version 2 uses files A and B, and version 3 uses files A, C and D.](../images/table-versions.svg)

## Three layers

| Layer | What it holds | In a lake | In a puddle or a pond |
| --- | --- | --- | --- |
| Files | The rows, by column | Parquet | Parquet |
| Table format | Which files make up the table, and its columns | Iceberg | DuckLake |
| Catalogue | Which tables exist, and the newest version of each | Nessie | SQLite or PostgreSQL |

## Files are never changed

A Parquet file is written once. To change a row, the run writes a new file with the corrected row and makes a new version of the table that uses it. The old file stays where it is.

That sounds wasteful, but it gives you three things:

- **Nobody sees half a change.** Until the new version is ready, everyone reads the old one. See [Transactions and concurrent writes](transactions-and-concurrent-writes.md).
- **You can look back.** The old version still exists, with all its files.
- **You can branch.** Two versions can share most of their files, so a full copy of a table costs almost nothing. [Write-audit-publish](write-audit-publish.md) and `phlo try` use this.

## An example from the shop

`fct_sales`, the sales table of the shop in the [Learn course](../learn/index.md), is a folder with nine Parquet files. Count the rows in all nine, and then count the rows in the table:

```bash
uv run phlo duckdb query "select count(*) from read_parquet('.phlo/ducklake/data/gold/fct_sales/*.parquet')"
uv run phlo duckdb query "select count(*) from gold.fct_sales"
```

| You read | Rows |
| --- | --- |
| The files in the folder | 5,508 |
| The table | 723 |

The shop sold 723 items. The table was built again several times, and each time Phlo wrote a new file and left the old one. Only the catalogue knows that the newest file is the table and that the other eight are its past.

You can also ask for the past. Every change has a number:

```bash
uv run phlo duckdb query "select snapshot_id, snapshot_time from ducklake_snapshots('lake') order by 1"
uv run phlo duckdb query "select count(*) from raw.orders at (version => 14)"
uv run phlo duckdb query "select count(*) from raw.orders at (version => 22)"
```

Here version 14 has 19 orders, from the first day that was loaded, and version 22 has 36, from two days. In your project the numbers are different, because they depend on what you ran. Take two from the list.

## Look at it

On a lake, list the versions of a table and see what it is made of:

```bash
uv run phlo tables history raw.events
uv run phlo tables inspect raw.events
```

[Try a change on a branch](../guides/manage-catalog-branches-and-migrations.md#try-a-change-on-a-branch) goes through this step by step, on a copy you can change without harm.

## Old versions take up space

Old files are deleted only when you ask for it. Two jobs do that: [table maintenance](../guides/maintain-a-table.md) removes files that no version uses, and [retention](../guides/retain-data.md) removes old rows and old versions.

This also matters for privacy. A row you deleted today can still be read from yesterday's version, until that version is removed.

## Why an open format matters

Iceberg is a public standard. Spark, Snowflake, Databricks and others can read the same tables, and `phlo connect` prints [what to type into each](../guides/connect-tools.md). If you stop using Phlo, your tables stay readable.

## Related

- [Warehouses, lakes and lakehouses](warehouses-lakes-and-lakehouses.md)
- [Partitioning and small files](partitioning-and-small-files.md)
- [DuckLake details](../reference/ducklake-details.md)
