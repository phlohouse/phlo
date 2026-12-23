# Phlo documentation

Phlo is a Python framework for building a lakehouse: a place that collects data from many sources into tables you can query with SQL. You write short Python functions that say where data comes from and what it should look like. Phlo runs them, checks the rows, stores them in tables and shows you what happened.

It puts together tools that already exist, such as dlt for loading, Iceberg for tables, dbt for SQL, Dagster for schedules and Trino for queries. You can swap most of them for others.

**Phlo is alpha.** Use it to try things out, to develop and to build prototypes. The way it works can still change before version 1.0, so do not build something on it that must never break. The [support matrix](reference/support-matrix.md) says how far each part is.

## Start here

1. [Install Phlo](getting-started/install.md). You need Python and Docker.
2. [Build your first pipeline](getting-started/first-pipeline.md). In about ten minutes you have a project with one table in it.

Then choose:

- **You have not worked with data pipelines before.** Follow the course [Learn Phlo by building a lakehouse for a shop](learn/index.md). You build one complete project and meet each idea when you need it. It starts from an empty folder and does not need Docker, so you can skip the two steps above.
- **You have, and want to load your own data.** Follow [Connect your first API](guides/connect-your-first-api.md) or [Load files](guides/load-files.md).
- **You work with a coding agent.** [Use Phlo with coding agents](getting-started/coding-agents.md) shows how to give it these docs and let it use your project.

## Guides

Each guide does one job. They assume that you have finished the first pipeline.

| I want to | Guide |
| --- | --- |
| Load from an API | [Connect your first API](guides/connect-your-first-api.md) |
| Load from files or a database | [Ingest data](guides/ingest-data.md) |
| Stop bad rows | [Add quality checks](guides/add-quality-checks.md) |
| Build new tables with SQL | [Transform with dbt](guides/transform-with-dbt.md) |
| Change a table's columns | [Evolve a schema](guides/evolve-a-schema.md) |
| Test my project | [Test a project](guides/test-a-project.md) |
| Use other tools than the default ones | [Choose your stack](guides/choose-your-stack.md) |
| Let other programs read my tables | [Expose data](guides/expose-data.md) |
| Write tables to files | [Export files](guides/export-files.md) |
| Find out why something failed | [Monitor and debug](guides/monitor-and-debug.md) |
| Look up a `PHLO-` error | [Troubleshoot Phlo errors](guides/troubleshoot-errors.md) |
| Repair a failed run | [Recover a failed run](guides/recover-a-failed-run.md) |
| Get a message when something fails | [Send alerts](guides/send-alerts.md) |
| Make a backup | [Back up and restore](guides/back-up-and-restore.md) |
| Add sign-in and protect data | [Secure the stack](guides/secure-the-stack.md) |
| Run Phlo on a server | [Run in production](guides/run-in-production.md) |
| Move to a newer version | [Upgrade Phlo](guides/upgrade-phlo.md) |
| Look at complete examples | [Example lakehouses](guides/example-lakehouses.md) |
| Add something to Phlo | [Write a plugin](guides/write-a-plugin.md) |

## How Phlo works

These pages explain ideas. They have no steps to follow.

Each page explains one idea of data engineering with a diagram, and then how Phlo does it.

| About | Pages |
| --- | --- |
| The big picture | [How Phlo works](concepts/how-phlo-works.md), [the lifecycle](concepts/data-engineering-lifecycle.md), [warehouses, lakes and lakehouses](concepts/warehouses-lakes-and-lakehouses.md), [batch and streaming](concepts/batch-and-streaming.md), [plugins and capabilities](concepts/plugins-and-capabilities.md) |
| Storing data | [Rows and columns](concepts/rows-and-columns.md), [files and table formats](concepts/files-and-table-formats.md), [partitioning and small files](concepts/partitioning-and-small-files.md), [transactions](concepts/transactions-and-concurrent-writes.md), [how a query runs](concepts/how-a-query-runs.md) |
| Getting data in | [ETL and ELT](concepts/etl-and-elt.md), [full and incremental loads](concepts/full-and-incremental-loads.md), [late data](concepts/late-data.md), [retries without duplicates](concepts/retries-without-duplicates.md) |
| Modelling | [Bronze, silver and gold](concepts/bronze-silver-and-gold.md), [star schemas](concepts/star-schemas.md), [slowly changing dimensions](concepts/slowly-changing-dimensions.md), [metrics](concepts/metrics-and-the-semantic-layer.md) |
| Trusting data | [Data quality](concepts/data-quality.md), [write-audit-publish](concepts/write-audit-publish.md), [schema changes and contracts](concepts/schema-changes-and-contracts.md), [lineage](concepts/lineage.md), [freshness](concepts/freshness-and-service-levels.md) |
| Running it | [Orchestration](concepts/orchestration.md), [assets, partitions, and schedules](concepts/assets-partitions-and-schedules.md), [environments and deployment](concepts/environments-and-deployment.md), [observability](concepts/observability.md), [backups](concepts/backups-and-recovery.md) |
| Sharing and protecting | [Ways to serve data](concepts/ways-to-serve-data.md), [data products](concepts/data-products-and-ownership.md), [governance](concepts/governance-and-datasets.md), [privacy and access](concepts/privacy-and-access.md), [evidence and audit](concepts/evidence-audit-and-compliance.md) |

## Reference

Use these to look up a command, a setting or an exact rule:

- [CLI](reference/cli.md): every command and its options.
- [Configuration](reference/configuration.md): what you can put in `phlo.yaml`.
- [Settings inventory](reference/settings.md): every setting of every package.
- [Project layout](reference/project-layout.md): the files in a project.
- [Python API](reference/python-api.md): the decorators and functions you use in your code.
- [Plugin API](reference/plugin-api.md): the classes and files for writing a plugin.
- [Capabilities and plugins](reference/capabilities-and-plugins.md): how Phlo finds plugins and chooses between them.
- [Observatory extensions](reference/observatory-extensions.md): adding pages to Observatory.
- [Quality checks](reference/quality-checks.md): every check and its options.
- [Packages](reference/packages.md): what each package adds.
- [Support matrix](reference/support-matrix.md): how ready each part is.
- [Scale envelope](reference/scale-envelope.md): how much data is tested every night, and on what machine.
- [HTTP API](reference/http-api.md): every address of the Phlo API.
- [Auth and access](reference/auth-and-access.md): users, roles and what they may do.
- [Backup and restore](reference/backup-and-restore.md): what a backup contains.
- [Errors](reference/errors.md): every `PHLO-` error code, its cause, and its fix.
- [Glossary](reference/glossary.md): what the terms mean.
- [Templates](reference/templates.md): what `phlo init` can start you with.
- [Hooks and events](reference/hooks-and-events.md): running your own code when something happens.
- [Write-audit-publish details](reference/write-audit-publish.md): every setting and state of a run that is checked before it is published.
- [Security details](reference/security-details.md): what each security setting does.
- [API with several workers](reference/api-workers.md): settings for a busy API.
- [Upgrade details](reference/upgrade-details.md): what an upgrade plan contains and how it is undone.

## Architecture and contributing

[Architecture](architecture/index.md) records why Phlo is built as it is, with a [map of the services](architecture/service-topology.md). To work on Phlo itself, start with the [engineering map](contributing/engineering-map.md) and use the [verification matrix](contributing/verification-matrix.md) to choose which tests to run.
