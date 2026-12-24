# Turn it into answers

You have five raw tables. The owner has one question: what does the shop earn, per day, per category and per city?

You can answer that right now with one query. In this chapter you do that first, and then find out why it is not enough. After that you build tables that give the right answer, also next month and also when somebody else asks.

## 1. Ask the question right away

```bash
uv run phlo duckdb query "
  select c.city, sum(i.quantity * i.unit_price) as revenue
  from raw.order_items as i
  join raw.orders as o on o.order_id = i.order_id
  join raw.customers as c on c.customer_id = o.customer_id
  where o.status <> 'returned'
  group by c.city order by revenue desc"
```

```text
city     revenue
Leeds    1279.5
Cardiff  1026.0
Bristol  948.0
Glasgow  898.5
York     851.5
```

There is your answer, and it is right. At the end of this chapter you run the same query again, after another week of orders, and it is wrong.

There are other things you can see already. The query has to know how three tables fit together, that an amount is a quantity times a price, and that returned orders do not count. The next person who asks has to know all of that too, or gets another number.

So write each of those things down once, in tables that others can use.

## 2. Build a clean table of orders

The raw orders have their times as text, and nothing says on which *day* an order was placed. Create `transforms/silver/orders.sql`:

```sql
-- @key order_id
-- @owner Sales
select
    order_id,
    customer_id,
    status,
    cast(ordered_at as timestamp) as ordered_at,
    cast(ordered_at as date) as ordered_on
from raw.orders
```

Build it and look:

```bash
uv run phlo materialize orders
uv run phlo duckdb query "select order_id, status, ordered_at, ordered_on from silver.orders order by order_id limit 3"
```

```text
order_id  status  ordered_at           ordered_on
6101      paid    2025-03-03 09:54:00  2025-03-03
6102      paid    2025-03-03 18:38:00  2025-03-03
6103      paid    2025-03-03 08:36:00  2025-03-03
```

This is a *model*: a query whose result Phlo saves as a table. The folder and the file name give the table its name, so this one is `silver.orders`.

The lines that start with `-- @` are for Phlo:

- `@key order_id` says that there is one row per `order_id`. Phlo tests this each time it builds the table: the column may not be empty, and no value may appear twice. Those are the 2 checks in the output.
- `@owner Sales` names the team to ask about it.

## 3. Give each item an amount

Now the items. Create `transforms/silver/order_items.sql`:

```sql
-- @key item_id
-- @owner Sales
select
    item_id,
    order_id,
    product_id,
    quantity,
    cast(quantity * unit_price as decimal(12, 2)) as amount
from raw.order_items
```

From now on, nobody has to know how to work out an amount. `decimal(12, 2)` keeps exactly two digits after the point. The prices in the shop's database are floating-point numbers, and adding up many of those gives results such as 609.4999999. Use decimals for money.

```bash
uv run phlo materialize order_items
```

You are building in layers, and each has one job:

| Layer | Its job | Here |
| --- | --- | --- |
| `raw` | The data as it came | What you loaded in chapter 1 |
| `silver` | The same rows, but every column means one thing and has the right type | Orders and items |
| `gold` | Shaped for questions | Sales, customers and products, in a moment |

Many people say bronze where Phlo says raw. [Bronze, silver and gold](../concepts/bronze-silver-and-gold.md) explains the idea.

## 4. Check the sales against the money

The two sources know the same sales, and neither knows about the other. If they disagree, one is wrong. That makes this the most valuable check in the whole project.

A test is a query that looks for what should not exist. It passes when it finds nothing. Create `tests/payments_match_orders.sql`:

```sql
-- Orders where the payment company was paid another amount than the items add up to.
select p.order_id, p.amount as paid, sum(i.amount) as ordered
from raw.payments as p
left join silver.order_items as i on i.order_id = p.order_id
group by p.order_id, p.amount
having sum(i.amount) is distinct from cast(p.amount as decimal(12, 2))
```

It adds up the items of each order and compares that with what was paid. `is distinct from` is like `<>`, except that it also notices when one side is missing. Phlo sees that the test reads `silver.order_items`, and runs it each time that table is built:

```bash
uv run phlo materialize order_items
```

It now says `3 checks`. When a check fails, Phlo does not build the tables that depend on this one. A wrong number stops here and does not reach a report.

## 5. Build a star

Now look at how people ask questions. "Revenue by city", "orders by category", "items per day in York". Each has something you add up, and something you split it by. So make two kinds of table:

- A **fact** table with one row for each thing that happened. Here that is each item sold.
- **Dimension** tables that describe what you split by: who the customer was, what the product is.

Drawn on paper, the facts are in the middle with the dimensions around them, which is why this is called a *star schema*. [Star schemas](../concepts/star-schemas.md) has more on it.

The product dimension is simple. Create `transforms/gold/dim_products.sql`:

```sql
-- @key product_id
-- @owner Sales
select product_id, name, category
from raw.products
```

The customers have versions. For each one you want to know from when *until when* it was true. The end of one version is the start of the next, and `lead` looks up exactly that. Create `transforms/gold/dim_customers.sql`:

```sql
-- @key version_id
-- @owner Sales
select
    version_id,
    customer_id,
    name,
    city,
    cast(updated_at as timestamp) as valid_from,
    cast(lead(updated_at) over (partition by customer_id order by updated_at) as timestamp) as valid_to
from raw.customers
```

`partition by customer_id` keeps customers apart. The newest version has no next one, so its `valid_to` is empty.

In the fact table, each sale points to the version of the customer that was true *when the order was placed*. Create `transforms/gold/fct_sales.sql`:

```sql
-- @key item_id
-- @not-null customer_version_id, product_id
-- @owner Finance
select
    i.item_id,
    i.order_id,
    o.ordered_on,
    c.version_id as customer_version_id,
    i.product_id,
    i.quantity,
    i.amount,
    o.status = 'returned' as returned
from silver.order_items as i
join silver.orders as o on o.order_id = i.order_id
left join gold.dim_customers as c
    on c.customer_id = o.customer_id
    and o.ordered_at >= c.valid_from
    and (o.ordered_at < c.valid_to or c.valid_to is null)
```

Two choices in this query are worth a second look.

**Returned orders stay in.** They are marked, and not removed. Someone will ask how much is sent back, and you cannot answer that from rows you threw away.

**`left join` together with `@not-null`.** With an ordinary `join`, a sale whose customer is unknown would silently disappear, and the revenue would be a little too low. A `left join` keeps the sale with an empty customer, and `@not-null` then fails the build. You want to hear about it.

Build them:

```bash
uv run phlo materialize --select "group:gold"
```

```text
Run 3b2b72fd: 3 assets
  dim_customers, dim_products: started
  dim_customers, dim_products: done (4 checks)
  fct_sales: started
  fct_sales: done (4 checks)

Successfully materialized group:gold
```

Phlo built the dimensions first, because `fct_sales` reads one of them. You never told it the order.

## 6. Ask the question again

```bash
uv run phlo duckdb query "
  select c.city, sum(s.amount) as revenue
  from gold.fct_sales as s
  join gold.dim_customers as c on c.version_id = s.customer_version_id
  where not s.returned
  group by 1 order by 2 desc"
```

```text
city     revenue
Leeds    1279.50
Cardiff  1026.00
Bristol  948.00
Glasgow  898.50
York     851.50
```

The same numbers as at the start, from a query that is easier to write. One trap is left. The line `where not s.returned` decides what revenue *means*, and it is in your query and nowhere else. A colleague who forgets it gets another number, and both of you will be sure.

## 7. Define revenue once

A *metric* is a number with one definition that everyone uses. Start with the smallest one that works. Create `semantic/shop.yml`:

```yaml
semantic_models:
  - name: sales
    table: gold.fct_sales
    entities:
      - {name: item, type: primary, expr: item_id}
    dimensions:
      - {name: ordered_on, type: time, type_params: {time_granularity: day}}
      - {name: returned}
    measures:
      - {name: amount_kept, agg: sum, expr: amount}

metrics:
  - name: revenue
    description: What customers paid, without the orders they sent back.
    type: simple
    type_params: {measure: amount_kept}
    filter: "not returned"
```

It has two parts. `semantic_models` describes a table: what one row is (`entities`), what you can split by (`dimensions`) and what you can add up (`measures`). `metrics` gives a name to a number that people ask for. The rule about returned orders is now part of `revenue`.

Ask for the metric by name, and Phlo writes the SQL:

```bash
uv run phlo semantic query --metric revenue --by ordered_on
```

```text
ordered_on           revenue
2025-03-03 00:00:00  609.50
2025-03-04 00:00:00  774.50
2025-03-05 00:00:00  895.50
2025-03-06 00:00:00  752.00
2025-03-07 00:00:00  754.00
2025-03-08 00:00:00  662.50
2025-03-09 00:00:00  555.50
```

That is the revenue per day. For the category and the city, Phlo has to know about the other two tables. Describe them as well, and add a second metric. Change `semantic/shop.yml` to:

```yaml
semantic_models:
  - name: sales
    description: One row per item sold.
    table: gold.fct_sales
    entities:
      - {name: item, type: primary, expr: item_id}
      - {name: product, type: foreign, expr: product_id}
      - {name: customer, type: foreign, expr: customer_version_id}
    dimensions:
      - {name: ordered_on, type: time, type_params: {time_granularity: day}}
      - {name: returned}
    measures:
      - {name: amount_kept, agg: sum, expr: amount}
      - {name: orders, agg: count_distinct, expr: order_id}

  - name: products
    table: gold.dim_products
    entities:
      - {name: product, type: primary, expr: product_id}
    dimensions:
      - {name: category}

  - name: customers
    table: gold.dim_customers
    entities:
      - {name: customer, type: primary, expr: version_id}
    dimensions:
      - {name: city}

metrics:
  - name: revenue
    label: Revenue
    description: What customers paid, without the orders they sent back.
    type: simple
    type_params: {measure: amount_kept}
    filter: "not returned"
  - name: orders
    label: Orders
    description: Orders placed, returned or not.
    type: simple
    type_params: {measure: orders}
```

Under `entities`, `product` and `customer` are now in two places each. That is how Phlo knows which tables to join, and on what.

Now split by something from another table:

```bash
uv run phlo semantic query --metric revenue --metric orders --by category
```

```text
category  revenue  orders
Kitchen   3586.00  80
Paper     643.00   66
Tea       774.50   84
```

If you add up the orders you get 230, although the shop had 136. An order with a mug and a notebook counts in two categories. That is correct, and it is a good reason to say in the description what a number counts.

`uv run phlo semantic compile --metric revenue --by city` prints the SQL, for the day you do not believe the number. [Metrics and the semantic layer](../concepts/metrics-and-the-semantic-layer.md) explains the idea behind this, and [Define metrics](../guides/define-metrics.md) lists everything you can write in the file.

## 8. Let a week go by

Until now you built each table yourself, in the right order. From now on you want to say "load the new days and rebuild everything". Phlo can see that `silver.orders` reads `raw.orders`. It cannot see which *load* writes that table, so tell it. Add to `phlo.toml`:

```toml
[phlo_transform.sources]
"raw.products" = "dlt_products"
"raw.customers" = "dlt_customers"
"raw.orders" = "dlt_orders"
"raw.order_items" = "dlt_order_items"
"raw.payments" = "dlt_payments"
```

On the left is the table, on the right the asset that writes it. Check that everything fits:

```bash
uv run phlo transform check
```

Now you need another week of orders. `shop.py`, the script in the top folder of your project, makes them up. Give it the first and the last day:

```bash
uv run python shop.py trade 2025-03-10 2025-03-16
```

```text
2025-03-10  20 orders, 4 returned
2025-03-11  21 orders, 2 returned
2025-03-12  21 orders, 3 returned
2025-03-13  20 orders, 2 returned
2025-03-14  16 orders, 2 returned
2025-03-15  20 orders, 5 returned
2025-03-16  17 orders, 2 returned
```

The new orders are in `source/shop.db`, and there are seven new files in `source/payments/`. One customer changed as well: on 11 March, Ada moved from Leeds to York.

Your tables do not know any of this yet. Load the new days and rebuild everything:

```bash
uv run phlo materialize --select "*" --partition-range 2025-03-10..2025-03-16
```

`"*"` means everything: first the loads, then the models that read them. When it is done, run the query from the start of this chapter again:

```bash
uv run phlo duckdb query "
  select c.city, sum(i.quantity * i.unit_price) as revenue
  from raw.order_items as i
  join raw.orders as o on o.order_id = i.order_id
  join raw.customers as c on c.customer_id = o.customer_id
  where o.status <> 'returned'
  group by c.city order by revenue desc"
```

```text
city     revenue
Leeds    2716.5
York     2409.5
Bristol  2158.5
Cardiff  2126.5
Glasgow  1769.0
```

And ask for the metric:

```bash
uv run phlo semantic query --metric revenue --by city
```

```text
city     revenue
Bristol  2158.50
Cardiff  2126.50
Glasgow  1769.00
Leeds    2427.50
York     1967.50
```

The two do not agree about Leeds and York, and the metric is right. The first query gives York 442.00 too much. The table `raw.customers` now has two rows for Ada, one for each address. The first query finds both and counts everything she ever bought twice, once in each city. It gave the right answer last week, and nobody changed it.

Your model knows better. Look at Ada in it:

```bash
uv run phlo duckdb query "
  select version_id, city, valid_from, valid_to
  from gold.dim_customers where name = 'Ada' order by valid_from"
```

```text
version_id               city   valid_from           valid_to
C01 2025-03-01T09:00:00  Leeds  2025-03-01 09:00:00  2025-03-11 08:30:00
C01 2025-03-11T08:30:00  York   2025-03-11 08:30:00
```

Each sale points to the version that was true when the order was placed. What she bought while she lived in Leeds stays with Leeds, and what she bought later counts for York.

One thing about the past *should* change. Ask for the revenue per day:

```bash
uv run phlo semantic query --metric revenue --by ordered_on
```

Friday 7 March now shows 654.50. At the end of last week it was 754.00. Orders from that day came back this week, and because you load by the day an order *changed*, the older days are corrected by themselves.

## What you have now

```text
shop/
├── phlo.toml                  which load writes which table
├── semantic/shop.yml          what revenue means
├── tests/                     the check against the payments
└── transforms/
    ├── silver/                orders, order_items
    └── gold/                  fct_sales, dim_customers, dim_products
```

All of it is text in one folder, so you can put it in git and see who changed what. If you like, do it now:

```bash
git init && git add . && git commit -m "Lakehouse for the shop"
```

The project already has a `.gitignore` that leaves out the tables, the shop's data and anything readable that is secret.

So far, nothing happens unless you type a command. That changes next.

**Next:** [Run it every day](run-it-every-day.md)

## Go further

- [Transform with Phlo Transform](../guides/transform-with-phlo-transform.md) for everything a model can do, such as building one day at a time
- [Transform with dbt](../guides/transform-with-dbt.md), if your team already uses dbt
- [Try a model change](../guides/try-a-model-change.md) before it touches the real tables
