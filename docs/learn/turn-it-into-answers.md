# Turn it into answers

You have five raw tables. In this chapter you build the tables that people use, and then answer the owner's question: what does the shop earn, per day, per category and per city?

You write SQL files. Phlo works out from the table names which one reads which, builds them in the right order, and checks the results.

## 1. Plan the layers

You could write one large query on the raw tables. The next question would need another large query, and soon two people would have two numbers for the same thing. So you build in steps, and each step has one job:

| Layer | Its job | Here |
| --- | --- | --- |
| `raw` | The data as it came | What you loaded in chapter 1 |
| `silver` | The same rows, but every column means one thing and has the right type | Orders and items |
| `gold` | Shaped for questions | Sales, customers, products |

Many people say bronze where Phlo says raw. [Bronze, silver and gold](../concepts/bronze-silver-and-gold.md) explains the idea.

## 2. Clean the orders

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

This is a *model*: a query whose result Phlo saves as a table. The folder and the file name give the table its name, so this one is `silver.orders`.

The lines that start with `-- @` are for Phlo:

- `@key order_id` says that there is one row per `order_id`. Phlo tests this each time it builds the table: the column may not be empty, and no value may appear twice.
- `@owner Sales` names the team to ask about it.

The items need one more thing, the amount. Create `transforms/silver/order_items.sql`:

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

`decimal(12, 2)` keeps exactly two digits after the point. Prices from the shop's database are floating-point numbers, and adding up many of those gives results such as 609.4999999. Use decimals for money.

## 3. Connect the models to the loads

Phlo knows that `silver.orders` reads `raw.orders`. It does not know yet which *load* writes that table. Add to `phlo.toml`:

```toml
[phlo_transform.sources]
"raw.products" = "dlt_products"
"raw.customers" = "dlt_customers"
"raw.orders" = "dlt_orders"
"raw.order_items" = "dlt_order_items"
"raw.payments" = "dlt_payments"
```

On the left is the table, on the right the asset that writes it. Now "build this table and everything it needs" includes the load. Check that everything fits, then build:

```bash
uv run phlo transform check
uv run phlo materialize --select "group:silver"
```

```text
Run c33a8dcb: 2 assets
  orders, order_items: started
  orders, order_items: done (4 checks)

Successfully materialized group:silver
```

The four checks come from the two `@key` lines. The folder of a model is its group, which is why `group:silver` finds both.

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

## 6. Ask the question

```bash
uv run phlo duckdb query "
  select c.city, sum(s.amount) as revenue
  from gold.fct_sales as s
  join gold.dim_customers as c on c.version_id = s.customer_version_id
  where not s.returned
  group by 1 order by 2 desc"
```

```text
city	revenue
Leeds	1279.50
Cardiff	1026.00
Bristol	948.00
Glasgow	898.50
York	851.50
```

There is your first answer. It also has a trap in it. The line `where not s.returned` decides what revenue *means*, and it is in your query and nowhere else. A colleague who forgets it gets another number, and both of you will be sure.

## 7. Define revenue once

A *metric* is a number with one definition that everyone uses. Create `semantic/shop.yml`:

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

It has two parts. `semantic_models` describes your three tables: how they connect (`entities`), what you can split by (`dimensions`) and what you can add up (`measures`). `metrics` gives names to the numbers people ask for. The rule about returned orders is now part of `revenue`.

Ask for a metric and what to split it by. Phlo writes the SQL, with the joins:

```bash
uv run phlo semantic query --metric revenue --metric orders --by category
```

```text
category	revenue	orders
Kitchen	3586.00	80
Paper	643.00	66
Tea	774.50	84
```

If you add up the orders you get 230, although the shop had 136. An order with a mug and a notebook counts in two categories. That is correct, and it is a good reason to say in the description what a number counts.

`uv run phlo semantic compile --metric revenue --by city` prints the SQL, for the day you do not believe the number. [Metrics and the semantic layer](../concepts/metrics-and-the-semantic-layer.md) explains the idea behind this, and [Define metrics](../guides/define-metrics.md) lists everything you can write in the file.

## 8. Let a customer move

Everything about versions was preparation for this. Let the shop trade for another week. On 11 March, Ada moves to York:

```bash
uv run python shop.py trade 2025-03-10 2025-03-16
uv run phlo materialize --select "*" --partition-range 2025-03-10..2025-03-16
```

`"*"` means everything: the loads first, then the models that read them. Look at Ada:

```bash
uv run phlo duckdb query "
  select version_id, city, valid_from, valid_to
  from gold.dim_customers where name = 'Ada' order by valid_from"
```

```text
version_id	city	valid_from	valid_to
C01 2025-03-01T09:00:00	Leeds	2025-03-01 09:00:00	2025-03-11 08:30:00
C01 2025-03-11T08:30:00	York	2025-03-11 08:30:00
```

And at what she bought:

```bash
uv run phlo duckdb query "
  select c.city, count(distinct s.order_id) as orders, sum(s.amount) as revenue
  from gold.fct_sales as s
  join gold.dim_customers as c on c.version_id = s.customer_version_id
  where c.name = 'Ada' group by 1"
```

```text
city	orders	revenue
Leeds	9	442.00
York	7	289.00
```

What she bought while she lived in Leeds stays with Leeds. If you had kept one row per customer, last week's report for Leeds would have become 442 lower overnight, and nobody would have known why.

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

The project already has a `.gitignore` that leaves out the tables and the secrets. Add the line `source/` to it, since the shop's data does not belong there either.

So far, nothing happens unless you type a command. That changes next.

**Next:** [Run it every day](run-it-every-day.md)

## Go further

- [Transform with Phlo Transform](../guides/transform-with-phlo-transform.md) for everything a model can do, such as building one day at a time
- [Transform with dbt](../guides/transform-with-dbt.md), if your team already uses dbt
- [Try a model change](../guides/try-a-model-change.md) before it touches the real tables
