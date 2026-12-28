A report is Markdown that starts with a fenced `report` block. The block is YAML and
says what the report reads and draws. The text below it shows those by name.

````markdown
```report
title: Sales by city
parameters: {since: 2026-01-01}
queries:
  days: |
    SELECT sold_on, city, sum(revenue) AS revenue
    FROM marts.daily_sales
    WHERE sold_on >= $since
    GROUP BY 1, 2 ORDER BY 1
  total: |
    SELECT sum(revenue) AS revenue, count(DISTINCT city) AS cities
    FROM marts.daily_sales WHERE sold_on >= $since
charts:
  daily: {query: days, type: line, x: sold_on, y: revenue, series: city, title: Revenue by day}
stats:
  headline:
    - {label: Revenue, value: total.revenue, format: ",.0f"}
    - {label: Cities, value: total.cities}
tables:
  days:
    columns:
      sold_on: {label: Day, format: "%d %b %Y"}
      revenue: {label: Revenue, format: ",.2f", bar: true}
    limit: 50
```

# {{ value:total.cities }} cities brought in {{ value:total.revenue | ,.0f }}.

The first paragraph is the summary that a reader stops at.

{{ stats:headline }}

{{ chart:daily }}

::: callout warn Look at this
Leeds has sold nothing since {{ param:since }}.
:::

{{ table:days }}
````

**Queries** are one `SELECT` each, in the SQL of the project's query engine, and name
tables as `schema.table`. A query returns at most 100,000 rows, each column with its own
name. There are no `sources`: phlo runs the SQL.

**Parameters** stand in the SQL as `$name`. A list is written `IN ($names)`. Whoever may
query the tables can change the values on the report's page.

**Charts** have a `query`, a `type` (`line`, `bar` or `point`), an `x` and a `y`. They can
have a `series`, `title`, `subtitle`, `x_label`, `y_label`, `y_format` such as `'.1%'`,
`labels: true` and `highlight: last`. For anything else give `query` and a `vega_lite`
spec, without data in it.

**Tables** show a query's rows with `{{ table:query }}`. `columns` gives a column a
`label`, a `format`, a `bar`, `warn_below` or `warn_above`.

**Values** go anywhere in the text: `{{ value:query.column | ,.0f }}`, from a query that
returns one row. Formats are Python's, and `%d %b %Y` for dates.

**Blocks**: `::: callout info Title`, with `good`, `warn` and `bad` too, up to `:::`.
`:::: cards` around several `::: card` puts them side by side.

**Shared parts**: `include: [library/sales.yml]` takes queries, charts and tables from
another file in the `reports` folder.

QueryMD draws the page, and its [format reference](https://github.com/phlohouse/querymd/blob/main/docs/report-format.md)
has every setting.
