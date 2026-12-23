# What data engineering is

Data engineering is the work of collecting data from the places where it is made and turning it into tables that people can rely on.

## An example

A shop has a web site, a payment service and a spreadsheet of suppliers. The owner asks: how much did we sell last week, per supplier?

The answer is in there somewhere, but:

- the orders are in the web site's database, which was built to take orders, not to answer questions
- some orders appear twice, because the web site tried again after an error
- the payment service calls the customer `cust_id` and the web site calls it `customer`
- the spreadsheet was last updated in March

You could copy everything into one spreadsheet and fix it by hand. That works once. Next week you do it again, and when the numbers look odd, nobody can say why.

Data engineering does the same job in a way that you can repeat, check and explain.

## The steps

![Data goes from a shop database, a payment API and files through four steps: ingest, store, transform and serve. Checking, running on time and watching apply to all four.](../images/data-engineering-lifecycle.svg)

| Step | What happens | In the example |
| --- | --- | --- |
| Ingest | Fetch data and store it | Copy new orders every night |
| Store | Keep it in tables | One table for orders, one for suppliers |
| Transform | Turn it into something useful | Remove double orders and add up sales per supplier |
| Check | Look for mistakes | Every order has an amount above zero |
| Orchestrate | Run it all in order and on time | Load at 06:00, then add up |
| Serve | Let people use it | A chart the owner can open |
| Observe | See whether it worked | A message when last night's load failed |

You do not need all of these on the first day. Most projects start with the first two.

## Who does what in Phlo

Phlo does not do each step itself. It puts together well-known tools and gives you one way to use them:

| Step | Tool |
| --- | --- |
| Ingest | dlt |
| Store | Iceberg, Nessie and MinIO |
| Transform | dbt |
| Check | Pandera |
| Orchestrate | Dagster |
| Serve | Trino |
| Observe | Observatory, and `phlo logs` |

Each has its own page in this series.

## Try it

Look at the table you made in the first tutorial. In your project's folder:

```bash
uv run phlo trino query "select event_id, name, value from iceberg.raw.events"
```

```text
"1-2025-01-15","alpha","10"
"2-2025-01-15","beta","20"
```

Now look at where it came from. Open `data/events.csv`. It has the same two records. Between the file and the table, Phlo fetched the rows, checked them, gave each one an id and stored them. The next pages go through those steps one at a time.

## More about the idea

[The data engineering lifecycle](../concepts/data-engineering-lifecycle.md) and [Batch and streaming](../concepts/batch-and-streaming.md).

## Next

[Your first Phlo project](02-your-first-phlo-project.md) looks at the files and services you have.
