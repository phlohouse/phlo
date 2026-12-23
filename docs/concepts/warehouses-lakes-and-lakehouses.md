# Warehouses, lakes and lakehouses

These are three ways to keep data for analysis. They differ in who holds the files and who decides what a table is.

![A warehouse has its own query engine and its own storage. A data lake is only files. A lakehouse has files, a table format and catalogue on top, and several query engines above that.](../images/warehouse-lake-lakehouse.svg)

## Warehouse

A warehouse, such as Snowflake or BigQuery, is one product that stores your tables and answers your queries. You load data in and ask with SQL.

It is easy to use and quick. In return, your data is mainly reached through that product, and you pay its price for each question or each copy.

## Data lake

A data lake is a place for files, such as an Amazon S3 bucket. It is cheap, and it takes anything: tables, images, logs.

But a folder of files is not a table. Nothing says which files belong together or what the columns are. If someone reads while a file is being replaced, they get half of the old data and half of the new.

## Lakehouse

A lakehouse keeps the files and adds what was missing. A *table format* records which files make up a table, and a *catalogue* records which tables exist. That gives you what a warehouse has: columns with types, changes that happen all at once, and older versions you can go back to.

Because the files and the format are open, more than one program can use the same table. One team can query it with Trino while another reads it with DuckDB, without a copy.

## An example from the shop

You can measure the difference between a lake and a lakehouse. The shop in the [Learn course](../learn/index.md) keeps its sales in a folder with nine Parquet files. Count the rows twice, first as a lake and then as a lakehouse:

```bash
uv run phlo duckdb query "select count(*) from read_parquet('.phlo/ducklake/data/gold/fct_sales/*.parquet')"
uv run phlo duckdb query "select count(*) from gold.fct_sales"
```

The first says 5,508 and the second 723. The files are the same. Eight of them are older versions of the table, and only the table format knows that. Someone who just reads the folder gets a number that is more than seven times too high.

## How Phlo does it

Phlo builds a lakehouse on your machine or your server. There are three sizes, and your code is the same on each:

| Stack | Files | Table format | Catalogue | Queries |
| --- | --- | --- | --- | --- |
| puddle | A folder | DuckLake | A SQLite file | DuckDB |
| pond | SeaweedFS | DuckLake | PostgreSQL | DuckDB |
| lake | MinIO | Iceberg | Nessie | Trino |

If you are not sure, start small. [One command](../guides/move-between-stacks.md) moves the tables to a bigger stack.

You may already have a warehouse. Phlo can [copy tables out of it and back](../guides/connect-warehouses.md).

## Which one do you need

- **A few people, small data, no wish to run anything:** a warehouse, or a puddle.
- **Data that has to stay on your own machines, or that several tools must read:** a lakehouse.
- **Files nobody queries, such as photos or old exports:** a plain bucket is enough.

## Related

- [Choose your stack](../guides/choose-your-stack.md)
- [Files and table formats](files-and-table-formats.md) for what makes files into a table
- [How a query runs](how-a-query-runs.md)
