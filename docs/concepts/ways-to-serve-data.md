# Ways to serve data

A finished table is worth nothing until somebody uses it. People and programs want it in different ways, and no single way suits them all.

![Finished tables leave the lakehouse in three ways. Query with Trino, for charts and SQL tools. Copy to PostgreSQL, for apps over REST or GraphQL. Send exports, to a client's bucket, SFTP server or warehouse.](../images/ways-to-serve-data.svg)

## Query, copy or send

**Query it.** A chart tool or a person with SQL asks the query engine directly. There is no copy, so they always see the newest rows. On a lake that engine is Trino. On a puddle or a pond the tool brings its own, DuckDB. A question takes a second or so. That is fine for a person, and too slow for an application that asks a thousand times a minute.

**Copy it.** Put finished tables in a normal database and let applications read them there. Looking up one row takes milliseconds. The copy is as old as the last time you made it.

**Send it.** Write files, and deliver them to someone outside: a client, a partner, another department. They get a fixed copy, and do not need access to your systems.

## An example from the shop

Three people want the sales of the shop in the [course](../learn/index.md), and each gets them in another way:

| Who | What they said | What they get |
| --- | --- | --- |
| Finance | "We work in a spreadsheet." | A CSV file every morning, in the same place |
| Marketing | "Our dashboard should show the revenue." | An address that the dashboard asks for `revenue` by `city` |
| A colleague | "I know SQL, just give me access." | The tables, read with DuckDB |

Finance could have had access to the tables too. But then they would need SQL, and they would have to know that returned orders do not count.

Ask what people do with the data before you decide. Someone who asks for "access" may only want a file, and someone who wants a new file every hour may need a dashboard.

[Share it with others](../learn/share-it-with-others.md) sets up all three.

## How Phlo does it

| Who needs it | Use | Start here |
| --- | --- | --- |
| Power BI, Tableau, Metabase, DBeaver | `phlo connect` | [Connect tools](../guides/connect-tools.md) |
| Someone who writes Python or SQL | Notebooks, or Observatory's Query page | [Use notebooks](../guides/use-notebooks.md) |
| An application, over REST or GraphQL | A copy in PostgreSQL | [Expose data](../guides/expose-data.md) |
| People who want the outcome, not the tables | A report | [Write a report](../guides/write-reports.md) |
| A client who wants files or a filled table | `@phlo.export` | [Export and send files](../guides/export-files.md#4-store-the-passwords-of-the-destinations) |
| Your own warehouse | An export to Snowflake, BigQuery or Databricks | [Connect warehouses](../guides/connect-warehouses.md) |
| A coding agent | `phlo-mcp` | [Coding agents](../getting-started/coding-agents.md) |

To see which tools can connect, and what to type into one:

```bash
uv run phlo connect
uv run phlo connect metabase
```

## Things to decide

- **Which tables?** Offer gold tables, not raw ones. Once a chart uses a raw table, you cannot change it any more.
- **Whose number is it?** If five tools each calculate revenue, you get five answers. [Define metrics](metrics-and-the-semantic-layer.md) once.
- **Who may see it?** By default a new project asks for no password. Before you let others in, read [Secure the stack](../guides/secure-the-stack.md). A copy or an exported file is outside your control as soon as it has left.

## Related

- [Rows and columns](rows-and-columns.md) for why an application wants a different database
- [Privacy and access](privacy-and-access.md)
- [Data products and ownership](data-products-and-ownership.md)
