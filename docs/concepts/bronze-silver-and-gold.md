# Bronze, silver and gold

Raw data and a finished report are far apart. If you try to cover that distance in one query, nobody can follow it. So most teams go in stages, and many call them bronze, silver and gold. You may also hear *medallion architecture*, or raw, staging and marts.

![The same orders in three tables. Bronze has a repeated row, a test order and mixed spelling. Silver has two clean orders. Gold has one row for 15 January, with two orders and revenue of 55.00.](../images/bronze-silver-gold.svg)

## What each stage is for

| Stage | What is in it | Who reads it |
| --- | --- | --- |
| Bronze | Data as it came, with its mistakes | You, when you look for the cause of something |
| Silver | One row for each real thing, with right types and one spelling | People who write queries |
| Gold | Answers: totals per day, joined and named the way people talk | Everyone else |

Three stages are common. Two are fine for a small project, and some tables need four.

## Why it helps

- **You can start again.** Bronze keeps the original. When a rule turns out wrong, change it and build silver and gold once more.
- **A mistake is fixed once.** Clean a country code in silver, and every gold table gets it right.
- **You know where to look.** Is it wrong in bronze? Then the source sent it. Is it right in silver and wrong in gold? Then it is the last query.

## An example from the shop

Follow one order through the shop in the [Learn course](../learn/index.md). On 4 March at 20:07, Ivo buys three packs of mint tea and a notebook. The next morning he sends them back.

**Bronze** has what the shop's database said. The times are text, the status is a word, and the items are in another table without an amount:

```text
raw.orders
order_id  customer_id  status    ordered_at
6212      C09          returned  2025-03-04T20:07:00

raw.order_items
item_id  order_id  product_id  quantity  unit_price
6212-1   6212      P06         3         5.0
6212-2   6212      P07         1         7.0
```

**Silver** has the same facts in a form you can work with. There is a day to group by, and each item has its amount:

```text
silver.orders
order_id  customer_id  status    ordered_on
6212      C09          returned  2025-03-04

silver.order_items
item_id  order_id  product_id  quantity  amount
6212-1   6212      P06         3         15.00
6212-2   6212      P07         1         7.00
```

**Gold** answers a question. Ivo's 22.00 is not in it, because he sent everything back:

```text
gold.daily_sales, added up for one day
sold_on     revenue
2025-03-04  774.50
```

With the returned orders, that day would show 999.50. If somebody asks where the difference comes from, silver still has every order, and you can point at them.

[Turn it into answers](../learn/turn-it-into-answers.md) writes these models one by one.

## How Phlo does it

Loads write to the schema `raw`, which is your bronze. Silver and gold are SQL models. Each is a file, and folders keep the stages apart:

```text
workflows/transforms/dbt/models/
├── silver/
│   └── orders_clean.sql
└── gold/
    └── daily_revenue.sql
```

A new project can start with an example of each stage:

```bash
uvx --from "phlo[defaults]" phlo init shop --template dbt-medallion
```

In Observatory, the **Map** page shows which table each one is built from.

## Rules that keep it tidy

1. **Bronze is only written by loads.** Never correct a row by hand there. The next load would undo it.
2. **Each stage reads the one before it.** A gold table that reads bronze repeats the cleaning, and will do it slightly differently.
3. **Point people at gold.** If they build charts on bronze, you cannot change anything any more.
4. **Check at each border.** Is the shape right on the way into bronze? Is every order there once in silver? Do the totals agree in gold?

## Related

- [ETL and ELT](etl-and-elt.md)
- [Star schemas](star-schemas.md) for the shape of the gold tables
- [Transform with dbt](../guides/transform-with-dbt.md) or [with Phlo Transform](../guides/transform-with-phlo-transform.md) to write the models
