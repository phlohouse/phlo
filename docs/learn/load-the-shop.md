# Load the shop's data

In this chapter you create the project and load five tables from two sources. You start with one small file, and see it in a table within a few minutes. Then you break it, find out why it broke, and add the line of code that prevents it. The other tables follow the same pattern.

## 1. Create the project

```bash
uvx --python 3.14 --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle --template online-shop
cd shop
uv sync
```

The first command creates the folder `shop`, with a week of the shop's data in it. `--python 3.14` chooses a version of Python that Phlo supports, and uv downloads it if you do not have it. `uv sync` installs Phlo for this project, which takes a minute or two the first time. It comes from GitHub, because this course uses parts that are newer than the latest release, 0.20.

You run every other command from this folder, and each starts with `uv run`.

Two things in this folder belong to the shop:

```text
shop.py             makes up the data
source/
├── shop.db         the shop's database
└── payments/       one file per day
    ├── 2025-03-03.csv
    ├── 2025-03-04.csv
    └── ...
```

`shop.py` is a small Python script that stands in for a real shop. It makes up orders, payments and customers, and writes them into `source/`. It has already made the week of 3 to 9 March 2025. In the next chapter you run it to get more days. You never have to change it.

`source/` is where you load from. It holds the shop's own database, and the files that the payment company sent.

Always look at the data before you load it:

```bash
head -4 source/payments/2025-03-03.csv
```

```text
payment_id,order_id,method,amount,paid_at
PAY-6101,6101,wallet,15.5,2025-03-03T09:54:00
PAY-6102,6102,card,115.0,2025-03-03T18:38:00
PAY-6103,6103,card,6.0,2025-03-03T08:36:00
```

One row is one payment. `payment_id` tells them apart. That is all you need to know to load it.

## 2. Load the first file

Your own code goes in the folder `workflows`. The file you make now is also called `shop.py`, but it is another file than the script in the top folder: this one holds your loads.

Create `workflows/ingestion/shop.py`:

```python
"""Loads from the shop's database and from the payment company's files."""

import pandas as pd
import pandera.pandas as pa

import phlo


class Payment(pa.DataFrameModel):
    payment_id: str
    order_id: int
    method: str
    amount: float
    paid_at: str


@phlo.ingest.dlt(
    table_name="payments",
    unique_key="payment_id",
    validation_schema=Payment,
    group="shop",
    owner="Finance",
)
def payments(partition_date: str):
    """The payment company's file for one day."""
    return pd.read_csv(f"source/payments/{partition_date}.csv")
```

Now load the file of 3 March:

```bash
uv run phlo materialize dlt_payments --partition 2025-03-03
```

```text
Run 06224b03 for 2025-03-03: 1 asset
  dlt_payments: started
  dlt_payments: done (17 rows, 1 check)

Successfully materialized dlt_payments
```

And ask the table a question:

```bash
uv run phlo duckdb query "select method, count(*) as payments, sum(amount) as amount from raw.payments group by method"
```

```text
method  payments  amount
card    14        539.5
wallet  3         70.0
```

You have a lakehouse with one table in it. Look at the code again, now that you have seen what it does. It has three parts:

- **`payments`** is an ordinary function. It gets a day and returns the rows of that day.
- **`Payment`** says what a row looks like: its columns and their types.
- **`@phlo.ingest.dlt(...)`** makes it something that Phlo can run. It saves the rows in the table `raw.payments`. `group` and `owner` say where it belongs and which team to ask about it.

A function like this is called an *asset*. Phlo names this one `dlt_payments`, after dlt, the library that saves the rows. To *materialise* an asset is to run it and save the result.

## 3. Load it again

The table has 17 payments. Load the same day once more. Before you count, think about what you expect:

```bash
uv run phlo materialize dlt_payments --partition 2025-03-03
uv run phlo duckdb query "select count(*) as payments from raw.payments"
```

```text
payments
17
```

Not 34. That is what `unique_key="payment_id"` does. When a row arrives with an id that is already in the table, it takes the place of the old one.

This matters more than it seems. One day a load will fail at night, and you want to run it again without first working out how far it got. A load that you can repeat without harm is called *idempotent*. [Retries without duplicates](../concepts/retries-without-duplicates.md) shows what can go wrong without it.

## 4. Keep a bad row out

Now cause a problem. Open `source/payments/2025-03-04.csv` in your editor, put a minus sign in front of the first amount, and save it. Then load that day:

```bash
uv run phlo materialize dlt_payments --partition 2025-03-04
uv run phlo duckdb query "select payment_id, amount from raw.payments where amount < 0"
```

```text
payment_id  amount
PAY-6201    -52.0
```

Nothing failed. You now have a payment of less than nothing, and it makes your total too low. Phlo did what you asked: you said that an amount is a number, and this is a number.

So say what you really mean. Change `Payment` in `workflows/ingestion/shop.py` to:

```python
class Payment(pa.DataFrameModel):
    payment_id: str
    order_id: int
    method: str = pa.Field(isin=["card", "wallet"])
    amount: float = pa.Field(gt=0)
    paid_at: str
```

`gt=0` means greater than zero, and `isin` lists the values that are allowed. Load the day again:

```bash
uv run phlo materialize dlt_payments --partition 2025-03-04
```

```text
Did not materialize dlt_payments
  dlt_payments: PanderaContractValidationError: Pandera contract validation failed: 1 of 22 rows failed: amount fails greater_than(0) (1) (not retried: the same input fails the same way on every attempt)
```

This time the load fails and tells you why. It does so *before* it saves anything, so a file with one bad row changes nothing in your table. Someone has to look at it, and that is what you want.

Take the minus sign out again and load the day once more. The right row replaces the wrong one, because it has the same id:

```bash
uv run phlo materialize dlt_payments --partition 2025-03-04
uv run phlo duckdb query "select count(*) as payments, min(amount) as smallest from raw.payments"
```

```text
payments  smallest
39        5.0
```

Write a rule only for what must *always* be true. "An amount is above zero" is such a rule. "There are at least ten payments a day" is not, because one quiet Tuesday would stop your loads.

## 5. Load the rest of the week

You do not have to type each day:

```bash
uv run phlo materialize dlt_payments --partition-range 2025-03-03..2025-03-09
uv run phlo duckdb query "select count(*) as payments, sum(amount) as amount from raw.payments"
```

```text
payments  amount
136       5584.0
```

Loading days that are in the past is called a *backfill*. Two of these days were there already, and as you now know, that does no harm.

## 6. Load the orders from the database

The other source is the shop's own database. The function has to run a query now, and not read a file. Everything around it stays the same.

Replace the top of `workflows/ingestion/shop.py` with:

```python
"""Loads from the shop's database and from the payment company's files."""

import sqlite3
from contextlib import closing

import pandas as pd
import pandera.pandas as pa

import phlo


def ask_shop(query: str, *values: str) -> pd.DataFrame:
    """Run a query on the shop's database."""
    with closing(sqlite3.connect("source/shop.db")) as database:
        return pd.read_sql(query, database, params=values)
```

The top is everything above `class Payment`. `ask_shop` runs a query, and the other loads will use it as well.

Before you write the next one, there is a question to answer. Which orders belong to a day? The obvious answer is "those placed on that day". Now think about this order:

- On Tuesday a customer orders a kettle. You load Tuesday.
- On Friday the kettle comes back. The shop changes the status of *Tuesday's* order to `returned`.

If you load by the day an order was *placed*, you never look at Tuesday again, and your revenue stays too high for ever. So load by the day an order was last *changed*. The shop keeps that in `updated_at`. Add to `workflows/ingestion/shop.py`:

```python
class Order(pa.DataFrameModel):
    order_id: int
    customer_id: str
    status: str = pa.Field(isin=["paid", "returned"])
    ordered_at: str
    updated_at: str


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=Order,
    group="shop",
    owner="Sales",
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return ask_shop("select * from orders where date(updated_at) = ?", partition_date)
```

Load one day and look at it:

```bash
uv run phlo materialize dlt_orders --partition 2025-03-05
uv run phlo duckdb query "select order_id, status, ordered_at, updated_at from raw.orders order by order_id limit 3"
```

```text
order_id  status    ordered_at           updated_at
6212      returned  2025-03-04T20:07:00  2025-03-05T07:45:00
6301      paid      2025-03-05T12:25:00  2025-03-05T12:25:00
6302      paid      2025-03-05T15:14:00  2025-03-05T15:14:00
```

The first order was placed on 4 March and came back on the 5th. That is exactly the one you would have missed. Because of `unique_key`, it replaces the paid version if you had loaded that already.

Phlo calls such a day a *partition*. [Partitioning and small files](../concepts/partitioning-and-small-files.md) says more about them.

## 7. Load the customers, and keep their history

The database has one row per customer. When Ada moves from Leeds to York, the shop overwrites her city. After that, nobody can tell that her orders in March came from Leeds, unless you kept it.

So do not save *customers*. Save *versions of customers*. Add to `workflows/ingestion/shop.py`:

```python
class Customer(pa.DataFrameModel):
    version_id: str
    customer_id: str
    name: str
    email: str
    city: str
    updated_at: str


@phlo.ingest.dlt(
    table_name="customers",
    unique_key="version_id",
    validation_schema=Customer,
    group="shop",
    owner="Sales",
    partitioned=False,
    pii={"email": "hash"},
)
def customers():
    """Every version of every customer that a load has seen."""
    return ask_shop("select customer_id || ' ' || updated_at as version_id, * from customers")
```

Three things are new here:

- **The key is made in the query.** It joins the customer and the moment the row last changed, such as `C01 2025-03-01T09:00:00`. The same version replaces itself. A new version is added next to the old one. [Slowly changing dimensions](../concepts/slowly-changing-dimensions.md) compares this with other ways to do it.
- **`partitioned=False`** loads the whole table each time, and not one day of it. There are only twelve customers, so that is the simplest thing that works.
- **`pii={"email": "hash"}`** replaces the email address with a code before it is saved. Nobody who counts sales needs the address. PII stands for personally identifiable information.

The code is made with a secret key, so that nobody can find an address by trying many. Make that key once per project:

```bash
uv run python -c "import secrets; print(secrets.token_hex(32))" | uv run phlo secrets set PHLO_PII_HASH_KEY --stdin
```

Phlo stores it encrypted, in `.phlo/secrets.sops.env`. Do not make a second one later: with another key, the same address gets another code. Now load the customers and look:

```bash
uv run phlo materialize dlt_customers
uv run phlo duckdb query "select customer_id, name, email, city from raw.customers limit 3"
```

```text
customer_id  name  email                                city
C01          Ada   e2464355f1d5c0f9e4548c58e8af231f...  Leeds
C02          Ben   d8736b509aad8da11ac191aa191cc8f4...  Cardiff
C03          Cem   6a6bd6f8651f8c888c7a6614ac623a1c...  Leeds
```

Your codes will differ, because your key does. The same address always gives the same code, so you can still see that two rows are the same person, but not who. [Privacy and access](../concepts/privacy-and-access.md) has more on this.

## 8. Load the last two tables

The products and the items in each order are left. You have seen everything in this code before, so read it and check that you know what each line does. Add to `workflows/ingestion/shop.py`:

```python
class Product(pa.DataFrameModel):
    product_id: str
    name: str
    category: str
    price: float = pa.Field(gt=0)
    updated_at: str


@phlo.ingest.dlt(
    table_name="products",
    unique_key="product_id",
    validation_schema=Product,
    group="shop",
    owner="Sales",
    partitioned=False,
)
def products():
    """Everything the shop sells."""
    return ask_shop("select * from products")


class OrderItem(pa.DataFrameModel):
    item_id: str
    order_id: int
    product_id: str
    quantity: int = pa.Field(gt=0)
    unit_price: float = pa.Field(ge=0)


@phlo.ingest.dlt(
    table_name="order_items",
    unique_key="item_id",
    validation_schema=OrderItem,
    group="shop",
    owner="Sales",
)
def order_items(partition_date: str):
    """What was in the orders that were placed on one day."""
    query = """
        select order_items.*
        from order_items join orders using (order_id)
        where date(orders.ordered_at) = ?
    """
    return ask_shop(query, partition_date)
```

All five loads are in the group `shop`, so you can run them together. First ask what the command would do, without doing it:

```bash
uv run phlo materialize --select group:shop --partition-range 2025-03-03..2025-03-09 --dry-run
```

```text
Dry run - would build:

  dlt_products, dlt_customers
  dlt_order_items, dlt_orders, dlt_payments [2025-03-03]
  dlt_order_items, dlt_orders, dlt_payments [2025-03-04]
  ...
  dlt_order_items, dlt_orders, dlt_payments [2025-03-09]
```

Customers and products have no days, so they are loaded once. The rest is loaded once for each day. Run it:

```bash
uv run phlo materialize --select group:shop --partition-range 2025-03-03..2025-03-09
```

It takes less than a minute. Then check the result against the source:

```bash
uv run phlo duckdb query "select count(*) as orders, count(*) filter (where status = 'returned') as returned from raw.orders"
uv run python -c "import sqlite3; print(sqlite3.connect('source/shop.db').execute('select count(*) from orders').fetchone())"
```

```text
orders  returned
136     13
(136,)
```

The shop has 136 orders and so do you. Always do a check like this after a first load. It takes a minute, and it is the only way to know that nothing is missing.

## What you have now

```text
shop/
├── shop.py          makes up the data
├── source/          the data it made
└── workflows/
    └── ingestion/
        └── shop.py  your five loads
```

You wrote about 130 lines, and most of them say what a row looks like. You did not write how to save a table, how to replace a row, or how to check a value.

The rows are in Parquet files in `.phlo/ducklake/`, together with a small database that knows which file belongs to which table. [Files and table formats](../concepts/files-and-table-formats.md) explains how that works.

The tables in `raw` hold the data as it came. It is correct, but not easy to use yet: times are stored as text, and nothing tells you what the shop earned. That is next.

**Next:** [Turn it into answers](turn-it-into-answers.md)

## Go further

- [Write a load in Python](../guides/ingest-data.md) for loading from an API or a real database
- [Control how rows are written](../guides/control-how-rows-are-written.md) for more than replacing on a key
- [Data quality](../concepts/data-quality.md) on what is worth checking
- [Full and incremental loads](../concepts/full-and-incremental-loads.md) on when to stop loading a whole table each time
