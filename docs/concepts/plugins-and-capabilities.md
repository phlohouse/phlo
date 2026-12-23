# Plugins and capabilities

Phlo itself does not know how to talk to Trino, Iceberg or dbt. Each is a separate package, and you can replace one with another. This page explains how that works, which helps when you choose your services or write a package of your own.

![Your workflows stay the same. For each job, such as storing tables or running queries, one package does it by default and others can take its place.](../images/swap-a-part.svg)

## The two words

A **capability** is a job that has to be done, such as storing tables or running queries.

A **plugin**, also called a provider, is a package that does it.

| Job (capability) | Done by default by | Could also be done by |
| --- | --- | --- |
| Store tables (`table_store`) | Iceberg | DuckLake, Delta, ClickHouse |
| Keep the list of tables (`catalog`) | Nessie | DuckLake, Polaris |
| Store files (`object_store`) | MinIO | RustFS, Amazon S3, Google Cloud Storage, Azure |
| Run queries (`query_engine`) | Trino | DuckDB, ClickHouse |
| Run things on time (`orchestrator`) | Dagster | Airflow, DBOS |
| Build tables from SQL (`transformation`) | dbt | Phlo Transform |

Your code names the job, not the package. That is why the same workflow runs on Trino or on DuckDB.

## How Phlo finds a plugin

Install the package, and Phlo finds it:

```bash
uv add phlo-clickhouse
uv run phlo plugin list
```

You do not register it anywhere.

If two installed packages can do the same job, say which one to use in `phlo.yaml`:

```yaml
capabilities:
  defaults:
    query_engine: trino
```

## When a plugin cannot do something

Not every package can do everything. DuckLake, for example, has no branches, and [write-audit-publish](write-audit-publish.md) needs them.

Each plugin says what it can do. If you ask for something it cannot do, Phlo stops before it runs anything and tells you. It does not carry on without it.

## What a plugin can add

| You want to add | Kind of plugin |
| --- | --- |
| A container that starts with the others | Service |
| A new way to load data | Asset provider |
| A database, catalog or query engine | Resource provider |
| A command for `phlo` | CLI |
| Something that reacts when a run starts or fails | Hook |

[Write a plugin](../guides/write-a-plugin.md) builds one step by step.

## Related

- [Choose your stack](../guides/choose-your-stack.md)
- [Capabilities and plugins](../reference/capabilities-and-plugins.md) for the full list and the Python interfaces
- [Packages](../reference/packages.md) for what exists and how well each is supported
