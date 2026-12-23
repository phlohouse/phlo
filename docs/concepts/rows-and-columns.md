# Rows and columns

A database that takes orders and a database that adds them up do opposite work. One reads and changes a single row at a time. The other reads a few columns of millions of rows. They keep the same table on disk in different ways.

![A table with three rows. Stored by row, the three amounts are spread over the file and all of it is read. Stored by column, the amounts are next to each other and only they are read.](../images/rows-and-columns.svg)

## Stored by row

PostgreSQL and MySQL keep each row together. To show or change one order, the database goes to one place on disk. That suits an application: a web shop, a booking system.

To add up all amounts, it has to read every row in full, with the names and addresses it does not need.

This kind of work is called OLTP, *online transaction processing*.

## Stored by column

A lakehouse keeps each column together, in files in a format called Parquet. To add up the amounts, it reads that one column and skips the rest. Values of one kind are also easy to compress, so the files are often much smaller.

Finding and changing one row is slow, because its values are spread out and files are replaced as a whole.

This kind of work is called OLAP, *online analytical processing*.

## An example from the shop

This is how much room each column takes in one file of `fct_sales`, the sales table of the shop in the [Learn course](../learn/index.md):

| Column | Bytes |
| --- | --- |
| `item_id` | 2,616 |
| `order_id` | 1,945 |
| `amount` | 652 |
| `customer_version_id` | 539 |
| `product_id` | 380 |
| `quantity` | 263 |
| `ordered_on` | 197 |
| `returned` | 102 |

To add up the revenue, the query engine needs `amount` and `returned`. That is 754 of 6,694 bytes, so it can leave almost nine tenths of the file alone. A database that stores by row would read all of it.

Look at `returned` too. It has a yes or a no for hundreds of sales, and it fits in 102 bytes, because long rows of the same value are easy to write down short. `item_id` is different in every row, so it takes the most room.

You can ask the same of your own files:

```bash
uv run phlo duckdb query "
  select path_in_schema as col, sum(total_compressed_size) as bytes
  from parquet_metadata('.phlo/ducklake/data/gold/fct_sales/*.parquet')
  group by 1 order by 2 desc"
```

This adds up all the files in the folder, so your numbers are higher. The proportions are about the same.

## Why not use one for both

A heavy query on the shop's own database can slow down the shop. That is the first reason to copy the data elsewhere before you analyse it. The second is that you want last year's data too, and the shop may have deleted it.

## How Phlo does it

Your tables are Parquet files on every [stack](../guides/choose-your-stack.md). Trino and DuckDB both read only the columns you name. So name them:

```sql
-- reads two columns
SELECT country, sum(amount) FROM raw.orders GROUP BY country;

-- reads every column
SELECT * FROM raw.orders;
```

Sometimes an application needs one row of a finished table, quickly and often. Trino is the wrong tool for that. [Copy the table to PostgreSQL](../guides/expose-data.md#publish-tables-to-postgres), which stores it by row, and let the application read it there.

Phlo itself uses both kinds. It keeps your data in Parquet, and its own records, such as runs and settings, in PostgreSQL or SQLite.

## Further reading

*Designing Data-Intensive Applications* by Martin Kleppmann and Chris Riccomini has a chapter, *Storage and Retrieval*, on how both kinds find data on disk.

## Related

- [How a query runs](how-a-query-runs.md)
- [Partitioning and small files](partitioning-and-small-files.md)
