# phlo-reports

Pages of text, charts and tables, written as Markdown and SQL files in your
project. [QueryMD](https://github.com/phlohouse/querymd) draws them, and phlo runs
their SQL on the project's query engine.

A report is `reports/<name>.md`:

````markdown
```report
title: Sales
queries:
  days: |
    SELECT sold_on, sum(revenue) AS revenue
    FROM marts.daily_sales
    GROUP BY 1 ORDER BY 1
charts:
  daily: {query: days, type: line, x: sold_on, y: revenue}
```

# Sales

{{ chart:daily }}

{{ table:days }}
````

Each report is an asset, `report_<name>`. It is built again after its tables load
and when you change it. Observatory has a page to write, preview and share them.

`reports/<name>.yml` says who can open it, and is optional:

```yaml
readers: {users: [ana@example.com], roles: [sales]}
editors: {users: [bo@example.com]}
cron: "0 7 * * 1"        # at a time, and not after each load
deliver_to: [client]     # a destination of exports.destinations in phlo.yaml
pdf: true                # needs Chrome, Chromium or Edge where reports are built
```

A report shows what the person who saved it may see, so sharing one never shows
more than they could see themselves.

## Installation

```bash
phlo services add reports
```

[Write a report](https://phlohouse.com/docs/guides/write-reports) is the guide.
