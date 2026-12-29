# phlo documentation

phlo is a Python framework for building a lakehouse: a place that collects data from many sources into tables you can query with SQL. You write short Python functions that say where data comes from and what it should look like. phlo runs them, checks the rows, stores them in tables and shows you what happened.

It puts together tools that already exist, such as dlt for loading, Iceberg for tables, dbt for SQL, Dagster for schedules and Trino for queries. You can swap most of them for others.

**phlo is alpha.** Use it to try things out, to develop and to build prototypes. The way it works can still change before version 1.0, so do not build something on it that must never break. The [support matrix](reference/support-matrix.md) says how far each part is.

## Start here

| If you | Start with |
| --- | --- |
| have not built data pipelines before | [The course](learn/index.md). It starts from an empty folder and does not need Docker. |
| have built them before | [Install phlo](getting-started/install.md), then [try it in ten minutes](getting-started/first-pipeline.md). You need Docker. |
| know phlo, and have a job to do | [The how-to guides](guides/index.md), sorted by what you want to do |
| let a coding agent write the code | [Use phlo with coding agents](getting-started/coding-agents.md) |

[Where to start](getting-started/index.md) says what each part of these docs is for.

## Concepts

Each page explains one idea of data engineering with a diagram, and then how phlo does it. There are no steps to follow.

| About | Pages |
| --- | --- |
| The big picture | [How phlo works](concepts/how-phlo-works.md), [the lifecycle](concepts/data-engineering-lifecycle.md), [warehouses, lakes and lakehouses](concepts/warehouses-lakes-and-lakehouses.md), [batch and streaming](concepts/batch-and-streaming.md), [packages and capabilities](concepts/plugins-and-capabilities.md) |
| Storing data | [Rows and columns](concepts/rows-and-columns.md), [files and table formats](concepts/files-and-table-formats.md), [partitioning and small files](concepts/partitioning-and-small-files.md), [transactions](concepts/transactions-and-concurrent-writes.md), [how a query runs](concepts/how-a-query-runs.md) |
| Getting data in | [ETL and ELT](concepts/etl-and-elt.md), [full and incremental loads](concepts/full-and-incremental-loads.md), [late data](concepts/late-data.md), [retries without duplicates](concepts/retries-without-duplicates.md) |
| Modelling | [Bronze, silver and gold](concepts/bronze-silver-and-gold.md), [star schemas](concepts/star-schemas.md), [slowly changing dimensions](concepts/slowly-changing-dimensions.md), [metrics](concepts/metrics-and-the-semantic-layer.md) |
| Trusting data | [Data quality](concepts/data-quality.md), [write-audit-publish](concepts/write-audit-publish.md), [schema changes and contracts](concepts/schema-changes-and-contracts.md), [lineage](concepts/lineage.md), [freshness](concepts/freshness-and-service-levels.md) |
| Running it | [Orchestration](concepts/orchestration.md), [assets, partitions, and schedules](concepts/assets-partitions-and-schedules.md), [environments and deployment](concepts/environments-and-deployment.md), [observability](concepts/observability.md), [backups](concepts/backups-and-recovery.md) |
| Sharing and protecting | [Ways to serve data](concepts/ways-to-serve-data.md), [data products](concepts/data-products-and-ownership.md), [governance](concepts/governance-and-data-products.md), [privacy and access](concepts/privacy-and-access.md), [evidence and audit](concepts/evidence-audit-and-compliance.md) |

## Reference

[Reference](reference/index.md) is for looking things up. The pages people open most:

- [Commands](reference/cli.md): what every command does.
- [Configuration](reference/configuration.md): everything you can write in `phlo.yaml`.
- [All settings](reference/settings.md): every environment variable.
- [Python API](reference/python-api.md): the options of your loads, models, checks and exports.
- [Packages](reference/packages.md): what each package adds.
- [Sign-in and permissions](reference/auth-and-access.md): who may do what.
- [HTTP API](reference/http-api.md): every address of the API.
- [Glossary](concepts/glossary.md): what the terms mean.

## Architecture and contributing

[Architecture](architecture/index.md) records why phlo is built as it is, with a [map of the services](architecture/service-topology.md). To work on phlo itself, start with the [engineering map](contributing/engineering-map.md) and use the [verification matrix](contributing/verification-matrix.md) to choose which tests to run.
