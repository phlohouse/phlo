# Packages and capabilities

phlo itself does not know how to talk to Trino, Iceberg or dbt. Each of those tools comes in a package of its own, and you can replace one with another. This page explains how that works, which helps when you choose your tools or write a package yourself.

![Your pipelines stay the same. For each job, such as storing tables or running queries, one package does it by default and others can take its place.](../images/swap-a-part.svg)

## Four words

- A **tool** is what you add to your stack, such as Trino or dbt.
- A **package** is what you install to get it, such as `phlo-trino`.
- A **service** is a program that keeps running, such as the Trino that answers your queries. Not every tool has one: dbt starts, builds your tables and stops.
- A **capability** is a job that some package has to do, such as storing tables or running queries.

| Job (capability) | Done by default by | Could also be done by |
| --- | --- | --- |
| Store tables (`table_store`) | Iceberg | DuckLake, Delta, ClickHouse |
| Keep the list of tables (`catalog`) | Nessie | DuckLake, Polaris |
| Store files (`object_store`) | MinIO | RustFS, Amazon S3, Google Cloud Storage, Azure |
| Run queries (`query_engine`) | Trino | DuckDB, ClickHouse |
| Run things on time (`orchestrator`) | Dagster | Airflow, DBOS |
| Build tables from SQL (`transformation`) | dbt | phlo-transform |

Your code names the job, not the package. That is why the same pipeline runs on Trino or on DuckDB.

## How phlo finds a package

Install the package, and phlo finds it:

```bash
uv add phlo-clickhouse
uv run phlo packages list
```

You do not register it anywhere.

If two installed packages can do the same job, say which one to use in `phlo.yaml`:

```yaml
capabilities:
  defaults:
    query_engine: trino
```

## When a package cannot do something

Not every package can do everything. DuckLake, for example, has no branches, and [write-audit-publish](write-audit-publish.md) needs them.

Each package says what it can do. If you ask for something it cannot do, phlo stops before it runs anything and tells you. It does not carry on without it.

## Write a package of your own

The code in a package that adds something to phlo is called a **plugin**. You meet that word only when you write one.

| You want to add | Kind of plugin |
| --- | --- |
| A container that starts with the others | Service |
| A new way to load data | Asset provider |
| A database, catalogue or query engine | Resource provider |
| A command for `phlo` | CLI |
| Something that reacts when a run starts or fails | Hook |

[Write a plugin](../guides/write-a-plugin.md) builds one step by step.

## Related

- [Choose your stack](../guides/choose-your-stack.md)
- [Plugin API](../reference/plugin-api.md) for the full list and the Python interfaces
- [Packages](../reference/packages.md) for what exists and how well each is supported
