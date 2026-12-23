# Load the shop's data

In this chapter you create the project and load five tables from two sources. At the end, a week of orders is in your lakehouse. You can load any day again without getting duplicates, and rows that make no sense are refused.

## 1. Create the project

This course uses parts of Phlo that are newer than the latest release, 0.20. These commands take Phlo straight from GitHub:

```bash
uvx --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle
cd shop
uv add "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo"
```

The first command creates the folder `shop`. The last one gives the project its own copy of Phlo. The first time takes a minute or two.

The parts in brackets are what this project is made of:

| Part | What it does |
| --- | --- |
| `puddle` | Keeps tables as files on your disk, in a format called DuckLake, and reads them with the DuckDB query engine |
| `dbos` | Starts your loads, keeps a record of them, and runs them on a schedule |
| `transform` | Builds new tables from SQL files |

You run every other command from this folder, and each starts with `uv run`.

## 2. Open the shop

Save [shop.py](https://raw.githubusercontent.com/phlohouse/phlo/main/examples/online-shop/shop.py) in the project's folder:

```bash
curl -O https://raw.githubusercontent.com/phlohouse/phlo/main/examples/online-shop/shop.py
```

It plays the systems you load from. It is not part of the lakehouse, and in a real project it would be the shop's own software. Open the shop and let it trade for a week:

```bash
uv run python shop.py open
uv run python shop.py trade 2025-03-03 2025-03-09
```

```text
The shop is open: 12 customers, 8 products.
2025-03-03  17 orders, 0 returned
2025-03-04  22 orders, 0 returned
2025-03-05  22 orders, 1 returned
2025-03-06  20 orders, 2 returned
2025-03-07  19 orders, 2 returned
2025-03-08  16 orders, 4 returned
2025-03-09  20 orders, 4 returned
```

There is now a folder `source/` with the shop's database, `shop.db`, and seven payment files. Look at one of them before you go on:

```bash
head -4 source/payments/2025-03-03.csv
```

```text
payment_id,order_id,method,amount,paid_at
PAY-6101,6101,wallet,15.5,2025-03-03T09:54:00
PAY-6102,6102,card,115.0,2025-03-03T18:38:00
PAY-6103,6103,card,6.0,2025-03-03T08:36:00
```

Looking at the source first saves time later. You want to know what one row is, which column identifies it, and which column says when it changed.

## 3. Say what a good row looks like

Before you load anything, write down what you expect. This is called a *schema*: the columns, their types, and rules for their values. Phlo compares every row with it *before* it saves anything, so a broken row never gets into a table.

Create `workflows/schemas/shop.py`:

```python
"""What each table must look like. A row that does not fit is never saved."""

from __future__ import annotations

import pandera.pandas as pa


class CustomerSchema(pa.DataFrameModel):
    version_id: str
    customer_id: str
    name: str
    email: str
    city: str
    updated_at: str


class ProductSchema(pa.DataFrameModel):
    product_id: str
    name: str
    category: str
    price: float = pa.Field(gt=0)
    updated_at: str


class OrderSchema(pa.DataFrameModel):
    order_id: int
    customer_id: str
    status: str = pa.Field(isin=["paid", "returned"])
    ordered_at: str
    updated_at: str


class OrderItemSchema(pa.DataFrameModel):
    item_id: str
    order_id: int
    product_id: str
    quantity: int = pa.Field(gt=0)
    unit_price: float = pa.Field(ge=0)


class PaymentSchema(pa.DataFrameModel):
    payment_id: str
    order_id: int
    method: str
    amount: float
    paid_at: str
```

Two kinds of rule are in there:

- **Types.** `price: float` refuses a price that is text. A column also refuses empty values, unless you allow them.
- **Values.** `gt=0` means greater than zero, `ge=0` means zero or more, and `isin` is a list of what is allowed.

Write a rule only for what must *always* be true. A price above zero is such a rule. "At least ten orders a day" is not, because one quiet Tuesday would stop your loads.

## 4. Load the first table

Create `workflows/ingestion/shop.py`:

```python
"""Loads from the shop's database and from the payment company's files."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import dlt
import pandas as pd

import phlo
from workflows.schemas.shop import (
    CustomerSchema,
    OrderItemSchema,
    OrderSchema,
    PaymentSchema,
    ProductSchema,
)

SOURCE = Path("source")


def read_shop(name: str, query: str, *values: str):
    """Run a query on the shop's database and hand the rows to dlt."""
    with closing(sqlite3.connect(SOURCE / "shop.db")) as database:
        rows = pd.read_sql(query, database, params=values)
    return dlt.resource(rows.to_dict(orient="records"), name=name)


@phlo.ingest.dlt(
    table_name="products",
    unique_key="product_id",
    validation_schema=ProductSchema,
    group="shop",
    owner="Sales",
    partitioned=False,
    cron="0 6 * * *",
)
def products():
    """Everything the shop sells."""
    return read_shop("products", "select * from products")
```

`read_shop` is an ordinary helper: it runs a query on the shop's database and returns the rows. The interesting part is the decorator, the lines that start with `@phlo.ingest.dlt`. They tell Phlo what to do with the rows that `products` returns:

| Setting | Meaning |
| --- | --- |
| `table_name` | Save them in the table `raw.products` |
| `unique_key` | `product_id` identifies a product. If a row with that id is already there, replace it |
| `validation_schema` | Check each row against this schema first |
| `group`, `owner` | Where it belongs, and which team to ask about it |
| `partitioned=False` | Load the whole table each time, and not one day of it |
| `cron` | When to load it by itself. You turn that on in chapter 3 |

A function like this is called an *asset*: something Phlo can build. This one is called `dlt_products`. Build it:

```bash
uv run phlo materialize dlt_products
```

```text
Run e2ca7bcd: 1 asset
  dlt_products: started
  dlt_products: done (8 rows, 1 check)

Successfully materialized dlt_products
```

*Materialise* means build it and save the result. The first time, Phlo also downloads the program that builds SQL models, about 100 MB. Read the table back:

```bash
uv run phlo duckdb query "select product_id, name, category, price from raw.products"
```

```text
product_id	name	category	price
P01	Teapot	Kitchen	24.0
P02	Mug	Kitchen	9.5
P03	Kettle	Kitchen	42.0
P04	Green tea	Tea	6.0
P05	Black tea	Tea	5.5
P06	Mint tea	Tea	5.0
P07	Notebook	Paper	7.0
P08	Postcards	Paper	4.0
```

There are only eight products, so loading all of them each time is the simplest thing that works. [Full and incremental loads](../concepts/full-and-incremental-loads.md) explains when that stops being a good idea.

## 5. Load the customers, and keep their history

The shop's database has one row per customer. When Ada moves from Leeds to York, the shop overwrites her city. After that, nobody can tell that her orders in March came from Leeds, unless you kept it.

So you do not save *customers*. You save *versions of customers*. Add to `workflows/ingestion/shop.py`:

```python
@phlo.ingest.dlt(
    table_name="customers",
    unique_key="version_id",
    validation_schema=CustomerSchema,
    group="shop",
    owner="Sales",
    partitioned=False,
    pii={"email": "hash"},
    cron="0 6 * * *",
)
def customers():
    """Every version of every customer that a load has seen."""
    return read_shop(
        "customers",
        "select customer_id || ' ' || updated_at as version_id, * from customers",
    )
```

The query makes a key from the customer and the moment the row last changed, such as `C01 2025-03-01T09:00:00`. Loading the same version twice replaces it with itself. Loading a new version adds a row next to the old one. [Slowly changing dimensions](../concepts/slowly-changing-dimensions.md) compares this with other ways to do it.

### Keep email addresses out

Nobody who counts sales needs a customer's email address. `pii={"email": "hash"}` replaces it with a code before it is saved. PII stands for personally identifiable information. The same address always gives the same code, so you can still see that two rows are the same person, but not who.

The code is made with a secret key, so that nobody can find an address by trying many. Make a key once per project:

```bash
uv run python -c "import secrets; print(secrets.token_hex(32))" | uv run phlo secrets set PHLO_PII_HASH_KEY --stdin
```

Phlo stores the key encrypted, in `.phlo/secrets.sops.env`. Do not make a second one later: with another key, the same address gets another code. Now load the customers and look:

```bash
uv run phlo materialize dlt_customers
uv run phlo duckdb query "select customer_id, name, email, city from raw.customers limit 3"
```

```text
customer_id	name	email	city
C01	Ada	e2464355f1d5c0f9e4548c58e8af231f...	Leeds
C02	Ben	d8736b509aad8da11ac191aa191cc8f4...	Cardiff
C03	Cem	6a6bd6f8651f8c888c7a6614ac623a1c...	Leeds
```

Your codes will differ, because your key does. [Privacy and access](../concepts/privacy-and-access.md) has more on this.

## 6. Load the orders one day at a time

Orders are different. There are more every day, and in a few years there may be millions. You do not want to read them all each morning, so you load one day at a time. Phlo calls such a day a *partition*.

The question is: which orders belong to a day? The obvious answer is "those placed on that day". Think about this one:

- On Tuesday a customer orders a kettle. You load Tuesday.
- On Friday the kettle comes back. The shop changes the status of *Tuesday's* order to `returned`.

If you load by the day an order was *placed*, you never look at Tuesday again, and your revenue is too high for ever. So load by the day an order was last *changed*. Add to `workflows/ingestion/shop.py`:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=OrderSchema,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
    freshness_hours=(26, 48),
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return read_shop("orders", "select * from orders where date(updated_at) = ?", partition_date)
```

Phlo passes the day to the function as `partition_date`. Because of `unique_key="order_id"`, the returned order replaces the paid one, and there is still only one row for it. `freshness_hours` says how old this table may get: a warning after 26 hours, and a problem after 48. You use that in chapter 3.

Load one day and look at it:

```bash
uv run phlo materialize dlt_orders --partition 2025-03-05
uv run phlo duckdb query "select order_id, customer_id, status, ordered_at from raw.orders limit 4"
```

```text
order_id	customer_id	status	ordered_at
6212	C09	returned	2025-03-04T20:07:00
6301	C01	paid	2025-03-05T12:25:00
6302	C01	paid	2025-03-05T15:14:00
6303	C03	paid	2025-03-05T12:45:00
```

The first row was ordered on 4 March and came back on the 5th. That is exactly the kind of row you would have missed.

### Load it again

Run the same command once more, then count:

```bash
uv run phlo materialize dlt_orders --partition 2025-03-05
uv run phlo duckdb query "select count(*) as orders from raw.orders"
```

There are still 19. A load that you can repeat without harm is called *idempotent*, and it matters more than it seems. When something fails at night, you want to run it again without first working out how far it got. [Retries without duplicates](../concepts/retries-without-duplicates.md) shows what can go wrong without it.

## 7. Load the items and the payments

Two tables are left. Add to `workflows/ingestion/shop.py`:

```python
@phlo.ingest.dlt(
    table_name="order_items",
    unique_key="item_id",
    validation_schema=OrderItemSchema,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
)
def order_items(partition_date: str):
    """What was in the orders that were placed on one day."""
    query = """
        select order_items.*
        from order_items join orders using (order_id)
        where date(orders.ordered_at) = ?
    """
    return read_shop("order_items", query, partition_date)


@phlo.ingest.dlt(
    table_name="payments",
    unique_key="payment_id",
    validation_schema=PaymentSchema,
    group="shop",
    owner="Finance",
    cron="0 6 * * *",
)
def payments(partition_date: str):
    """The payment company's file for one day."""
    rows = pd.read_csv(SOURCE / "payments" / f"{partition_date}.csv")
    return dlt.resource(rows.to_dict(orient="records"), name="payments")
```

The items are in the shop's database, so they use `read_shop` again, with a query that joins them to their orders. The payments come from files, and there the day is in the file's name. To Phlo it makes no difference where the rows come from.

## 8. Load the whole week

You have five assets in the group `shop`. First ask what a command would do, without doing it:

```bash
uv run phlo materialize --select group:shop --partition-range 2025-03-03..2025-03-09 --dry-run
```

```text
Dry run - would build:

  dlt_customers, dlt_products
  dlt_order_items, dlt_payments, dlt_orders [2025-03-03]
  dlt_order_items, dlt_payments, dlt_orders [2025-03-04]
  ...
  dlt_order_items, dlt_payments, dlt_orders [2025-03-09]
```

Customers and products have no days, so they are loaded once. The rest is loaded once for each day. Run it without `--dry-run`:

```bash
uv run phlo materialize --select group:shop --partition-range 2025-03-03..2025-03-09
```

It takes less than a minute. Loading past days like this is called a *backfill*. Check the result against what the shop printed:

```bash
uv run phlo duckdb query "select count(*) as orders, count(*) filter (where status = 'returned') as returned from raw.orders"
```

```text
orders	returned
136	13
```

The shop took 17 + 22 + 22 + 20 + 19 + 16 + 20 = 136 orders, and 13 came back. Always do a check like this after a first load. It takes a minute, and it is the only way to know that nothing is missing.

## What you have now

```text
shop/
├── shop.py                    the pretend shop
├── source/                    its database and the payment files
└── workflows/
    ├── ingestion/shop.py      five loads
    └── schemas/shop.py        what a good row looks like
```

The rows are Parquet files in `.phlo/ducklake/`, together with a small database that knows which file belongs to which table. [Files and table formats](../concepts/files-and-table-formats.md) explains how that works.

The tables in `raw` hold the data as it came. It is correct, but not easy to use yet: times are stored as text, and an amount appears nowhere. That is next.

**Next:** [Turn it into answers](turn-it-into-answers.md)

## Go further

- [Ingest data](../guides/ingest-data.md) for loading from an API or a real database
- [Control how rows are written](../guides/control-how-rows-are-written.md) for more than replacing on a key
- [Data quality](../concepts/data-quality.md) on what is worth checking
