# Learn Phlo from first principles

This series explains how data gets from where it is made to where people use it, for readers who have not done this before. It uses one small project all the way through. Each page explains one idea, then has you try it.

You do not need to know anything about data engineering. It helps if you can read a little Python and SQL and are comfortable typing commands.

Each page ends with links to the [concept pages](../concepts/data-engineering-lifecycle.md), which say more about the ideas behind it.

If you already know these ideas and want steps for a task, use the [guides](../guides/ingest-data.md).

## Before you start

Do [Build your first pipeline](../getting-started/first-pipeline.md). It takes about ten minutes and creates the project that every page here uses. Leave the services running.

To come back later, open a terminal in the project's folder and start them again:

```bash
cd my-lakehouse
uv run phlo services start
```

## The pages

Read them in order the first time. Each takes about five minutes, plus the time to try things.

| Page | What you learn |
| --- | --- |
| 1. [What data engineering is](01-what-data-engineering-is.md) | Why copying data is not enough |
| 2. [Your first Phlo project](02-your-first-phlo-project.md) | What the files and services in your project are for |
| 3. [Ingestion with dlt](03-ingestion-with-dlt.md) | How to load data, and load it again safely |
| 4. [Tables with Iceberg and Nessie](04-tables-with-iceberg-and-nessie.md) | How tables keep their history, and how to try a change on a copy |
| 5. [Orchestration with Dagster](05-orchestration-with-dagster.md) | How to run things in order and on time |
| 6. [Transformation with dbt](06-transformation-with-dbt.md) | How to turn loaded data into useful tables with SQL |
| 7. [Quality with Pandera](07-quality-with-pandera.md) | How to stop bad data |
| 8. [Schema evolution and contracts](08-schema-evolution-and-contracts.md) | How to change a table without breaking things for others |
| 9. [Observability](09-observability.md) | How to see what is going on |
| 10. [Incidents and debugging](10-incidents-and-debugging.md) | What to do when it breaks |
| 11. [Performance and cost](11-performance-and-cost.md) | How to make it faster |
| 12. [Extending Phlo](12-extending-phlo.md) | How to add something Phlo does not have |

Start with [What data engineering is](01-what-data-engineering-is.md).
