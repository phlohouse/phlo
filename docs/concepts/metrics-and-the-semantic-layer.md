# Metrics and the semantic layer

Ask three people for last month's revenue and you may get three numbers. One counted refunds, one used the order date and one the payment date. None of them made a mistake in SQL. They had different definitions.

![Three tools with their own rules show 1,240, 1,310 and 1,198. With one shared rule for revenue, all three show 1,240.](../images/one-metric-definition.svg)

## What a semantic layer is

A semantic layer is a list of your metrics with their exact rules, in one place. Tools ask it for "revenue by region", and it writes the SQL. Nobody types the rule again.

It has two kinds of word:

- **Metrics** are what you measure: revenue, orders, average order value.
- **Dimensions** are what you group or filter by: region, month, status.

## Why not a gold table

A gold table with revenue per day and region answers exactly that. For revenue per week and product you need another table, and then another.

A metric can be grouped by any of its dimensions, so you do not have to predict the question. Use both: gold tables for clean facts, and metrics on top for the rules.

## How Phlo does it

You describe metrics in files under `semantic/`, in the same format that dbt uses:

```yaml
semantic_models:
  - name: orders
    table: marts.orders
    dimensions:
      - {name: region}
      - {name: status}
      - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    measures:
      - {name: order_total, agg: sum, expr: amount}

metrics:
  - name: revenue
    label: Revenue
    type: simple
    type_params: {measure: order_total}
    filter: "status = 'complete'"
```

Then everyone asks for it by name:

```bash
uv run phlo semantic query -m revenue -b region
```

Notebooks, Observatory's **Metrics** page, the API, Superset and [coding agents](../getting-started/coding-agents.md) use the same definition. [Define metrics](../guides/define-metrics.md) goes through all of it.

On the Metrics page you pick a metric and what to group it by. Nobody has to know the SQL:

![Observatory's Metrics page: revenue grouped by day, with one row for each of three days.](../images/observatory-metric.png)

## Agree first, then write

The file is the easy part. The hard part is that finance and sales have to agree on what counts. Some advice:

- Start with the three numbers that people argue about most.
- Give two different things two names, such as `revenue_ordered` and `revenue_paid`.
- Put the reason for a rule in `description`.
- Change a definition in a pull request, so that people can see what changed and when.

## Related

- [Star schemas](star-schemas.md), the shape of table that metrics work best with
- [Data products and ownership](data-products-and-ownership.md)
