A report is Markdown that starts with a fenced `report` block. The block is YAML and
says what data the report reads and what it draws. The text below the block places
these items by name.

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

**Queries** are one `SELECT` each, in the SQL of the project's query engine. Name
tables as `schema.table`. A query returns at most 100,000 rows, and each column needs a
different name. There are no `sources`: phlo runs the SQL.

**Parameters** appear in the SQL as `$name`. For a list, write `IN ($names)`. While you write
a report, you can try other values in the preview.

**Charts** have a `query`, a `type` (`line`, `bar` or `point`), an `x` and a `y`. They can also
have a `series`, `title`, `subtitle`, `x_label`, `y_label`, `y_format` such as `'.1%'`,
`labels: true` and `highlight: last`. For any other chart, give a `query` and a `vega_lite`
spec with no data in it.

**Tables** show a query's rows with `{{ table:query }}`. Under `columns`, a column can have a
`label`, `format`, `bar`, `warn_below` or `warn_above`.

**Values** can go anywhere in the text: `{{ value:query.column | ,.0f }}`. The query must
return one row. Formats are the same as in Python, such as `%d %b %Y` for dates.

**Blocks**: start a callout with `::: callout info Title` and end it with `:::`. In place of
`info` you can use `good`, `warn` or `bad`. To put several `::: card` blocks side by side,
wrap them in `:::: cards`.

**Shared parts**: `include: [library/sales.yml]` reuses queries, charts and tables from
another file in the `reports` folder.

QueryMD draws the page, and its [format reference](https://github.com/phlohouse/querymd/blob/main/docs/report-format.md)
has every setting.
