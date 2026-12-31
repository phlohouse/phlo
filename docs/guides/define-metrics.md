# Define metrics

Two people who calculate "revenue" often get two numbers, because one counts cancelled orders and the other does not. Here you write the rule once, in a file. Observatory, notebooks, the API and Superset then all calculate it the same way. This is often called a semantic layer.

It works with Trino, DuckDB and ClickHouse.

## Before you start

You need a project with its services running, and finished tables to calculate from. The example uses `marts.orders` and `marts.customers`.

## 1. Describe your tables and metrics

Create `domains/shop/metrics/shop.yml`. If you know dbt's semantic models, this is the same format:

```yaml
semantic_models:
  - name: orders
    description: One row per order.
    table: marts.orders
    entities:
      - {name: order, type: primary, expr: order_id}
      - {name: customer, type: foreign, expr: customer_id}
    dimensions:
      - {name: status, label: Order status}
      - name: ordered_at
        type: time
        type_params: {time_granularity: day}
    measures:
      - {name: order_total, agg: sum, expr: amount}
      - {name: order_count, agg: count}

  - name: customers
    table: marts.customers
    entities:
      - {name: customer, type: primary, expr: customer_id}
    dimensions:
      - {name: region}

metrics:
  - name: revenue
    label: Revenue
    type: simple
    type_params: {measure: order_total}
    filter: "status = 'complete'"
  - {name: orders_placed, type: simple, measure: order_count}
  - name: average_order_value
    type: ratio
    numerator: revenue
    denominator: {name: orders_placed, filter: "status = 'complete'"}
```

The first part describes each table:

- `dimensions` are the columns you group and filter by, such as status, date or region.
- `measures` are the columns you add up or count. `agg` can be `sum`, `count`, `count_distinct`, `avg`, `min`, `max` or `sum_boolean`.
- `entities` are the columns that link tables. `customer` is in both tables, so revenue from `orders` can be grouped by the `region` in `customers`.
  The `primary` one must be unique in its table. If two rows have the same value, phlo refuses a metric that joins the table, because it would count rows twice.
- `expr` is the column or SQL to use. Leave it out if the name is the same.

The second part defines the metrics:

- `simple` uses one measure, with a filter if you like.
- `ratio` divides one metric by another.
- `derived` calculates with other metrics, for example `expr: "revenue - refunds"`.

A division by zero gives an empty value. If a metric needs two tables and one has no rows for a region, its count is 0 there and its sum is empty. Write `coalesce(refunds, 0)` to calculate with 0.

Running totals and conversion rates over time are not supported.

Check the definitions:

```bash
uv run phlo semantic validate
uv run phlo semantic list
```

## 2. Ask for metrics

In Observatory's **Query page**, or in a **notebook SQL cell**, select from `semantic.metrics`:

```sql
SELECT region, ordered_at__month, revenue, average_order_value
FROM semantic.metrics
WHERE status <> 'test'
ORDER BY revenue DESC
LIMIT 20
```

You do not write `GROUP BY`. Two things to know about names:

- Add `__month` to a date to group by month. You can also use `hour`, `day`, `week`, `quarter` and `year`.
- If two tables have a dimension with the same name, put the table first: `orders__status`.

A day, and anything longer, starts at midnight in your project's `timezone` when the column has a time zone. A column without one is taken as it is, and an hour is always an hour in UTC. To filter by days, use the day too: `WHERE ordered_at__day >= '2026-07-01'`.

`WHERE` can compare dimensions with values, but cannot use functions or subqueries. `HAVING`, `ORDER BY`, `LIMIT` and `OFFSET` work on the result, and empty values come last. phlo refuses anything else, such as a join or a `QUALIFY`, instead of leaving it out.

From the **command line**:

```bash
uv run phlo semantic query -m revenue -m average_order_value -b region -b ordered_at__month --limit 20
uv run phlo semantic compile -m revenue -b region   # the SQL, without looking at the tables
```

`phlo query "SELECT region, revenue FROM semantic.metrics"` reads the same metrics as SQL.

From a **coding agent** that uses [`phlo-mcp`](../getting-started/coding-agents.md#connect-the-mcp-server), the `list_metrics` and `query_metrics` tools read the same definitions, so the agent answers with your revenue and not its own.

Through the **API**:

```bash
curl -X POST "http://localhost:4000/api/v1/semantic/query?env=sandbox" \
  -H 'content-type: application/json' \
  -d '{"metrics": ["revenue"], "dimensions": ["region"], "order_by": ["-revenue"]}'
```

`GET /api/v1/semantic` lists the metrics and the dimensions each can use.

Without SQL, on Observatory's **Metrics** page: choose metrics and dimensions, and run them. **Open as semantic SQL** shows the same question in the Query page.

## Make a metric in Observatory

You can also make a metric without writing the file:

1. On the **Metrics** page, choose **Drafts**, then **New draft**.
2. Pick a table, what to count and what to split it by. Save the draft. At this point, only the Metrics page uses it.
3. Run the draft. Change it until the numbers are right.
4. Choose **Add to the project**. phlo writes the metric to the domain's `metrics/` folder and opens the change. If you [require a review](change-a-model.md#require-a-review), it waits for one.

After that, everything can use the metric. The draft is not removed, so delete it when you no longer need it.

People see only the data they are allowed to see, whichever way they ask.

## Choose the graphs on Home

Observatory's Home shows graphs of your metrics. Until you choose your own, phlo picks for you. It shows the first four metrics that have a date, by day, and up to two graphs that are split up. To choose your own:

1. On **Home**, open **The last 24 hours** and choose **Choose graphs**.
2. Drag a metric from the list onto Home, or press its plus button. **Each day** gives a graph with one bar for each day. The other choices split the metric up, for example **By region**.
3. Drag the graphs into the order you want. To remove a graph, press its cross.
4. To change a graph, choose its title. You can then change the title, the number of days, the order and the number of bars. You can also choose **As a percentage of the whole** for metrics that add up, such as revenue. You cannot use it for an average, because the parts of an average do not add up.
5. Choose **Save**.

Everyone in the project then sees these graphs. To go back to phlo's graphs, choose **Let phlo pick**.

phlo keeps your choice in `observatory/home.yml`. You can also write this file yourself:

```yaml
graphs:
  - metric: revenue
  - metric: revenue
    by: region
    title: Where we sell
    days: 28
    most: 10
  - metric: orders_placed
    by: status
    share: true
```

| Setting | What it does |
| --- | --- |
| `metric` | The metric to show. This is the only setting that you must give. |
| `by` | The dimension to split the metric by. Without it, the graph has one bar for each day. |
| `title` | What the graph is called |
| `days` | How many days it covers. If you leave it out, this is usually 28 by day and 7 when split. |
| `order` | `largest`, `smallest` or `name`. If you leave it out, a short run of numbers, such as the hours of a day, stays in number order. Other values show the largest first. |
| `most` | The largest number of bars to show in a split graph |
| `share` | `true` shows each part as a percentage of the whole |

You can only use `order`, `most` and `share` with `by`. To show no graphs on Home, write `graphs: []`. `phlo semantic validate` tells you when a graph names a metric or a dimension that does not exist.

## 3. Publish to BI tools

```bash
uv run phlo semantic publish            # every installed BI tool that takes semantic models
uv run phlo semantic publish --dry-run  # what would change
```

This works with Superset. Each table you described becomes a Superset dataset with the same name, with your dimensions as columns and your metrics ready to use. `phlo services start` publishes them too, once the tables have data.

phlo changes only what it published itself. Metrics that you add in Superset stay. If you already have a dataset with the same name, publishing stops and tells you.

A metric that uses more than one table cannot be shown in Superset. The command lists it as skipped, and it still works everywhere else.

To support another BI tool, see [Write a plugin](write-a-plugin.md).

## Differences from dbt

If you copy files from a dbt project:

- Replace `model: ref(...)` with `table: schema.table`.
- Filters can stay as they are. You can also write them as plain SQL.
- `defaults.agg_time_dimension` does nothing. Name the date you want to group by.
