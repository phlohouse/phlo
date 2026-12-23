# ETL and ELT

Data has to be fetched (*extract*), changed into a useful shape (*transform*) and stored (*load*). ETL and ELT are the same three words in a different order, and the order decides what you can still fix later.

![ETL changes data between the source and the useful table, so what it throws away is gone. ELT stores a raw table first and builds the useful table from it with SQL, as often as needed.](../images/etl-and-elt.svg)

## ETL: change it first

A program fetches the data, cleans it, and stores only the result. This was normal when storage was expensive.

The trouble comes later. Someone asks for a column you left out, or you find a mistake in the cleaning. The original is gone, and the source may not have it any more.

## ELT: store it first

Store the data as it came, then build useful tables from it with SQL. Storage is cheap, and query engines are quick enough to do the work.

When the rules change, you change the SQL and build the table again from the raw rows. Nothing has to be fetched a second time.

## An example from the shop

On 4 March, the shop in the [course](../learn/index.md) sells for 999.50. A week later the owner says that orders which were sent back should not count.

**With ETL**, the program added up the day before it stored it. The table has one row: 4 March, 999.50. How much of that came back? The table cannot say. You have to fetch the old orders again, if the shop still has them.

**With ELT**, the orders themselves are there, each with its status. You add one line to the model, `where not returned`, and build it again:

```text
sold_on     before  after
2025-03-04  999.50  774.50
```

Every other day is corrected in the same run, and the shop's database was not asked for anything.

## Some changes still come first

A few things should happen before the data is stored:

- **Personal data you do not need.** Once it is stored, it is in the files, the old versions and the backups. Remove it on the way in. See [Privacy and access](privacy-and-access.md).
- **Rows that cannot be right.** See [Data quality](data-quality.md).

## How Phlo does it

Phlo follows ELT, and does those two on the way in.

| Step | In Phlo |
| --- | --- |
| Extract and load | A function with `@phlo.ingest`, which fills a table such as `raw.orders` |
| Before the write | `validation_schema` checks each row, and `pii` hashes or drops personal data |
| Transform | A SQL model, run by dbt or Phlo Transform |

Keep the function small. It fetches rows and hands them over. If you find yourself joining and adding up in Python, that part probably belongs in a SQL model, where you can build it again without calling the source.

## Reverse ETL

Sometimes the finished table has to go back to a tool that people work in, such as a customer system or a partner's database. This is called reverse ETL. In Phlo it is an [export](../guides/export-files.md#4-store-the-passwords-of-the-destinations).

## Related

- [Write a load in Python](../guides/ingest-data.md)
- [Transform with dbt](../guides/transform-with-dbt.md)
- [Bronze, silver and gold](bronze-silver-and-gold.md) for how to arrange the tables
