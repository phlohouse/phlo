# Star schemas

You have clean tables. How should you arrange them, so that people can answer questions you have not thought of? The usual answer is about thirty years old and still good: one table for what happened, and one for each thing it happened to. Drawn on paper, it looks like a star.

![A sales table in the middle, with one row per item sold and columns for who, what, when, where and how much. Around it are the tables customer, product, day and store.](../images/star-schema.svg)

## Facts and dimensions

- A **fact** table records events: a sale, a visit, a delivery. It is long and narrow. It has numbers to add up, and keys that point to the other tables.
- A **dimension** table describes things: customers, products, days. It is short and wide. It has the words you group and filter by.

A question then almost writes itself. *Revenue by product category per month* is: add up `amount` from sales, grouped by `category` from product and `month` from day.

## An example from the shop

On 10 March, Ada buys three kettles and a notebook from the shop in the [Learn course](../learn/index.md). In the fact table that is two rows, almost all of it keys and numbers. There is one more key, `customer_version_id`, which is `C01 2025-03-01T09:00:00` in both:

```text
item_id  ordered_on  product_id  quantity  amount
6811-1   2025-03-10  P03         3         126.00
6811-2   2025-03-10  P07         1         7.00
```

The words are in the dimensions, once each:

```text
gold.dim_products
product_id  name      category
P03         Kettle    Kitchen
P07         Notebook  Paper

gold.dim_customers
version_id               name  city
C01 2025-03-01T09:00:00  Ada   Leeds
```

Put them together, and you can group by any of those words:

```sql
select p.category, c.city, sum(s.amount) as revenue
from gold.fct_sales as s
join gold.dim_products as p using (product_id)
join gold.dim_customers as c on c.version_id = s.customer_version_id
where not s.returned
group by 1, 2
```

Put `p.name` or `s.ordered_on` in the place of `c.city`, and you have another report from the same three tables. If the shop moves the notebook to a category "Gifts", it changes one row and every report follows.

[Chapter 2](../learn/turn-it-into-answers.md#5-build-a-star) builds this star.

## Say what one row is

Before you write any SQL, finish this sentence: *one row in this table is one ...* This is called the *grain*.

"One item on an order" is a good grain. "An order, or sometimes a refund" is not, and every sum over that table will need an explanation. If you are not sure, choose the smallest event. You can always add up. You cannot split a total again.

## Three kinds of fact table

| Kind | One row is | Example |
| --- | --- | --- |
| Transaction | One event | One item sold |
| Snapshot | One thing at one moment | The stock of each product at midnight |
| Accumulating | One process, updated as it moves on | An order: placed, packed, sent, delivered |

## Use the same dimensions everywhere

If sales and deliveries both use the same customer table, you can compare them per customer. If each team makes its own, "customer" means two things. A dimension that several facts share is called *conformed*.

## How Phlo does it

Facts and dimensions are SQL models in your gold stage. This one is `fct_sales.sql`, for dbt:

```sql
{{ config(materialized='table') }}

select
    item_id,
    customer_id,
    product_id,
    ordered_at,
    cast(ordered_at as date) as day,
    quantity,
    amount
from {{ ref('order_items_clean') }}
```

Then check the two things that break a star. `item_id` must be unique, or sums are too high. Every `customer_id` must exist in the customer table, or a join loses sales:

```yaml
version: 2

models:
  - name: fct_sales
    columns:
      - name: item_id
        data_tests: [not_null, unique]
      - name: customer_id
        data_tests:
          - relationships:
              arguments:
                to: ref('dim_customer')
                field: customer_id
```

With this in place, [metrics](metrics-and-the-semantic-layer.md) are easy to define: measures come from facts, and dimensions from dimension tables.

## When not to

For one report from one table, a single wide table is simpler. Start with a star when several questions share the same things.

## Further reading

*The Data Warehouse Toolkit* by Ralph Kimball and Margy Ross is the book on this subject. Its authors also keep a free [list of techniques](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/).

## Related

- [Slowly changing dimensions](slowly-changing-dimensions.md)
- [Bronze, silver and gold](bronze-silver-and-gold.md)
