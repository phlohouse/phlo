# Define metrics once: the semantic layer

Write a metric such as revenue or average order value once, in `semantic/*.yml`. Phlo then computes it the same way everywhere: through the phlo API, as `SELECT … FROM semantic.metrics` in the Query page and in notebook SQL cells, with `phlo semantic query`, on the Observatory Metrics page, and in Superset as a dataset whose saved metrics are the same definitions.

The definitions compile to the SQL dialect of the project's query engine (Trino, DuckDB and DuckLake, ClickHouse, or any engine that offers a read-only query path). Queries run through that engine's read-only path, the same one the Query page uses, so access policies, masking, row and time budgets and the query audit all apply.

The semantic layer is opt-in. A project without a `semantic/` folder has none, and nothing else changes.

## Before you start

- A project and its stack (`phlo init`, `phlo services start`).
- Tables to describe, for example dbt marts. A semantic model names a relation the way you would write it in the Query page (`marts.orders`), without the catalog.

## 1. Describe your tables and metrics

Create `semantic/shop.yml` in the project. The shape follows dbt's semantic models and metrics, so it reads the same to anyone who knows dbt:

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

- A **semantic model** is one relation. `entities` are its keys, `dimensions` are what you group and filter by, `measures` are aggregations (`sum`, `count`, `count_distinct`, `avg`, `min`, `max`, `sum_boolean`). `expr` is any SQL expression over the relation's columns; it defaults to the item's name.
- A **foreign entity** joins to the model whose **primary entity** has the same name. Here `orders.customer` joins `customers`, so `revenue` can be grouped by `region`. Joins only go from many to one, so a join never multiplies rows.
- A **metric** is `simple` (one measure, optionally filtered), `ratio` (one metric divided by another) or `derived` (an expression over other metrics, for example `expr: "revenue - refunds"`). Cumulative and conversion metrics are not supported.

Check the definitions:

```bash
uv run phlo semantic validate
uv run phlo semantic list
```

## 2. Ask for metrics

A query asks for metrics grouped by dimensions:

- A bare dimension name works when only one model has it. Otherwise qualify it with the model or its primary entity: `orders__status`, `order__status`.
- A time dimension takes a grain: `ordered_at__month` (`hour`, `day`, `week`, `month`, `quarter`, `year`).
- `where` filters rows by dimensions before aggregating. Filters compare dimensions with values (`=`, `<>`, `<`, `>`, `IN`, `BETWEEN`, `LIKE`, `IS NULL`, `AND`, `OR`, `NOT`, dates and intervals). Function calls and subqueries are refused.
- `having` filters the result by its own columns, and `order_by` sorts by them (`-revenue` for descending). Nulls sort last on every engine.

In the **Query page** or a **notebook SQL cell**:

```sql
SELECT region, ordered_at__month, revenue, average_order_value
FROM semantic.metrics
WHERE status <> 'test'
ORDER BY revenue DESC
LIMIT 20
```

The select list names metrics and dimensions (`AS` renames them), `GROUP BY` is implied, and the rest of the SQL works as written.

From the **command line**:

```bash
uv run phlo semantic query -m revenue -m average_order_value -b region -b ordered_at__month --limit 20
uv run phlo semantic compile -m revenue -b region   # the SQL it runs
```

`phlo semantic query` runs inside the service that is the query engine's client (phlo-api in a standard stack), where the engine's credentials are. `--local` runs it in your shell instead.

Through the **phlo API**:

```bash
curl -X POST "http://localhost:4000/api/v1/semantic/query?env=sandbox" \
  -H 'content-type: application/json' \
  -d '{"metrics": ["revenue"], "dimensions": ["region"], "order_by": ["-revenue"]}'
```

`GET /api/v1/semantic` lists the models, metrics and the dimensions each metric can use, and `POST /api/v1/semantic/compile` returns the SQL without running it. Querying needs the same permission as running a query in the Query page.

On the Observatory **Metrics** page, the Semantic layer view lists the metrics. Pick some, choose dimensions and grains, and run them. **Open as semantic SQL** opens the same question in the Query page.

## 3. Publish to BI tools

```bash
uv run phlo semantic publish            # every installed BI tool that takes semantic models
uv run phlo semantic publish --dry-run  # what would change
```

With Superset, each semantic model becomes a dataset of the same name on the database that points at the query engine. The dataset exposes every dimension the model can reach as a column, marks time dimensions as temporal, and carries the model's metrics as saved metrics. `phlo services start` publishes them too, so a fresh stack has them. Phlo only changes or removes datasets it published itself. If a dataset with the same name already exists, publishing stops and says so. Metrics you add to a published dataset in Superset stay there: phlo updates and removes only the metrics it wrote.

A metric that needs measures from more than one model (a derived metric over orders and refunds, for example) cannot be one Superset dataset metric. The publish report lists it as skipped. The API, the Query page and notebooks still compute it.

Another BI tool can take semantic models by registering a `semantic_sink` capability; see [Write a plugin](write-a-plugin.md).

## How queries are built

Each model that supplies a requested metric is aggregated on its own, with its many-to-one joins for the dimensions it needs. When metrics come from several models, their aggregates are joined on the requested dimensions, so a value present in only one of them is still reported. The result is a single read-only `SELECT`. The engine validates it like any other query: a metric reads only what the person asking is allowed to read, with masked columns still masked.

## Differences from dbt

- `table: schema.table` names the relation; `model: ref(...)` is refused because phlo projects do not have to use dbt.
- Filters are plain SQL over dimension names. dbt's `{{ Dimension('order__status') }}` and `{{ TimeDimension('order__ordered_at', 'month') }}` are also accepted.
- `defaults.agg_time_dimension` is ignored: group by a time dimension explicitly.
