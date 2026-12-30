# Packages

phlo is made of packages, and a project installs only the ones it needs. This page says what each one is for and how to add it.

- **How much you can rely on a package** is on [Package support](package-support.md). That page also says which ones `phlo init` installs for you.
- **Its settings** are in [All settings](settings.md), and **its ports** in [Services and ports](service-topology.md).
- **Its details** are in its README, which the name links to.

Add a package in the project's folder with `uv add`, for example:

```bash
uv add phlo-kafka
```

If the package has a service, add that too. This writes it into the stack and starts it:

```bash
uv run phlo services add kafka
```

## The core

| Package | What it does |
| --- | --- |
| [`phlo`](../../README.md) | The `phlo` command, `phlo.yaml`, and what your pipeline files import. |
| [`phlo-core-plugins`](../../packages/phlo-core-plugins/README.md) | A few sources, checks and services that everything else builds on. |
| [`phlo-api`](../../packages/phlo-api/README.md) | The HTTP API. Observatory and agents use it. |
| [`phlo-observatory`](../../packages/phlo-observatory/README.md) | Observatory, the web pages. On a [puddle](../guides/run-a-puddle-or-pond.md#add-observatory-to-a-puddle), `phlo-observatory[native]` runs it without a container. |
| [`phlo-mcp`](../../packages/phlo-mcp/README.md) | Lets [coding agents](../getting-started/coding-agents.md) look at the project and its tables. |
| [`phlo-monitor`](../../packages/phlo-monitor/README.md) | [`phlo monitor`](../guides/watch-in-a-terminal.md), a screen in the terminal that shows what is running. |

## Run things on a schedule

Choose one. See [Orchestration](../concepts/orchestration.md).

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-dagster`](../../packages/phlo-dagster/README.md) | Dagster, with its own web pages. A lake uses it. | |
| [`phlo-dbos`](../../packages/phlo-dbos/README.md) | Runs everything in phlo's own processes. A puddle and a pond use it. | [Run phlo on DBOS](../guides/run-phlo-on-dbos.md) |
| [`phlo-airflow`](../../packages/phlo-airflow/README.md) | Apache Airflow, the project's own or one you already run. | [Run phlo on Airflow](../guides/run-phlo-on-airflow.md) |

## Load data

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-dlt`](../../packages/phlo-dlt/README.md) | Loads what a Python function returns: from an API, for example. | [Load from an API](../guides/connect-your-first-api.md) |
| [`phlo-sling`](../../packages/phlo-sling/README.md) | Copies tables from other databases. | [Copy tables from another database](../guides/copy-tables-from-a-database.md) |
| [`phlo-files`](../../packages/phlo-files/README.md) | Reads files from folders, SFTP, buckets and mailboxes. | [Load files](../guides/load-files.md) |
| [`phlo-stencil`](../../packages/phlo-stencil/README.md) | Loads Excel workbooks that share a layout into typed tables. | [Load Excel workbooks](../guides/load-excel-workbooks.md) |
| [`phlo-kafka`](../../packages/phlo-kafka/README.md) | Reads messages from Kafka in small batches. | [Load messages from Kafka](../guides/load-from-kafka.md) |
| [`phlo-airbyte`](../../packages/phlo-airbyte/README.md) | Runs connections in an Airbyte that you run. | [Sync Airbyte connections](../guides/sync-airbyte-connections.md) |
| [`phlo-fivetran`](../../packages/phlo-fivetran/README.md) | Runs connections in Fivetran. | [Sync Fivetran connections](../guides/sync-fivetran-connections.md) |

## Shape and check data

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-dbt`](../../packages/phlo-dbt/README.md) | Runs dbt models. | [Transform with dbt](../guides/transform-with-dbt.md) |
| [`phlo-transform`](../../packages/phlo-transform/README.md) | Runs SQL models with phlo's own engine. | [Transform with phlo-transform](../guides/transform-with-phlo-transform.md) |
| [`phlo-pandera`](../../packages/phlo-pandera/README.md) | Checks tables. | [Add quality checks](../guides/add-quality-checks.md) |

## Store tables

A *table format* turns files into tables. A project has one main one. See [Files and table formats](../concepts/files-and-table-formats.md).

| Package | What it does |
| --- | --- |
| [`phlo-iceberg`](../../packages/phlo-iceberg/README.md) | Iceberg tables. A lake uses it. |
| [`phlo-nessie`](../../packages/phlo-nessie/README.md) | Nessie, the catalogue of a lake. It adds branches to Iceberg tables. |
| [`phlo-polaris`](../../packages/phlo-polaris/README.md) | Polaris, another catalogue for Iceberg tables. |
| [`phlo-ducklake`](../../packages/phlo-ducklake/README.md) | DuckLake tables. A puddle and a pond use it. |
| [`phlo-delta`](../../packages/phlo-delta/README.md) | Delta tables. |
| [`phlo-clickhouse`](../../packages/phlo-clickhouse/README.md) | Tables in ClickHouse, a database made for fast reports. [Guide](../guides/keep-tables-in-clickhouse.md) |

## Store files

The files of a lake or a pond need an *object store*. Without one of the last three, it runs in your stack.

| Package | What it does |
| --- | --- |
| [`phlo-minio`](../../packages/phlo-minio/README.md) | MinIO. A lake uses it. |
| [`phlo-seaweedfs`](../../packages/phlo-seaweedfs/README.md) | SeaweedFS. A pond uses it. |
| [`phlo-rustfs`](../../packages/phlo-rustfs/README.md) | RustFS, another choice. |
| [`phlo-s3`](../../packages/phlo-s3/README.md) | A bucket in Amazon S3 or a service that works like it. |
| [`phlo-gcs`](../../packages/phlo-gcs/README.md) | A bucket in Google Cloud Storage. |
| [`phlo-azure`](../../packages/phlo-azure/README.md) | A container in Azure storage. |

[Keep tables in your own bucket](../guides/keep-tables-in-your-bucket.md) sets up the last three.

## Run queries

| Package | What it does |
| --- | --- |
| [`phlo-trino`](../../packages/phlo-trino/README.md) | Trino. A lake uses it. |
| [`phlo-duckdb`](../../packages/phlo-duckdb/README.md) | DuckDB, inside phlo's own process. A puddle and a pond use it. |
| [`phlo-snowflake`](../../packages/phlo-snowflake/README.md) | Runs the project's queries and models in Snowflake. Also connects to it as a source or destination. |
| [`phlo-bigquery`](../../packages/phlo-bigquery/README.md) | Connects to BigQuery as a source or destination. |
| [`phlo-databricks`](../../packages/phlo-databricks/README.md) | Connects to Databricks as a source or destination. |
| [`phlo-postgres`](../../packages/phlo-postgres/README.md) | PostgreSQL. The stack keeps its own records there, and you can publish tables to it. |

## Give data to people

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-reports`](../../packages/phlo-reports/README.md) | Pages of text, charts and tables that update after your tables load. | [Write a report](../guides/write-reports.md) |
| [`phlo-superset`](../../packages/phlo-superset/README.md) | Superset, for charts and dashboards. | [Serve data](../guides/expose-data.md) |
| [`phlo-postgrest`](../../packages/phlo-postgrest/README.md) | A web API for tables in PostgreSQL. | [Serve data](../guides/expose-data.md) |
| [`phlo-hasura`](../../packages/phlo-hasura/README.md) | A GraphQL API for tables in PostgreSQL. | [Serve data](../guides/expose-data.md) |

## Know what is going on

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-alerting`](../../packages/phlo-alerting/README.md) | Tells you when something fails. | [Send alerts](../guides/send-alerts.md) |
| [`phlo-github`](../../packages/phlo-github/README.md), [`phlo-jira`](../../packages/phlo-jira/README.md) | Make an issue from a problem, or from what somebody asks for. | [Make issues](../guides/make-issues.md) |
| [`phlo-clickstack`](../../packages/phlo-clickstack/README.md) | Logs, traces and metrics in one place. The one to choose. | [Add observability](../guides/add-observability.md) |
| [`phlo-otel`](../../packages/phlo-otel/README.md) | Sends traces to any tool that takes OpenTelemetry. | [Add observability](../guides/add-observability.md) |
| [`phlo-grafana`](../../packages/phlo-grafana/README.md), [`phlo-prometheus`](../../packages/phlo-prometheus/README.md), [`phlo-loki`](../../packages/phlo-loki/README.md), [`phlo-alloy`](../../packages/phlo-alloy/README.md) | Dashboards, metrics, logs, and the program that collects them. | [Add observability](../guides/add-observability.md) |
| [`phlo-observe-plugin`](../../packages/phlo-observe-plugin/README.md) | Collects events about runs and keeps them. | |
| [`phlo-pgweb`](../../packages/phlo-pgweb/README.md) | A web page to look into PostgreSQL. It can be set to only read. | |
| [`phlo-lineage`](../../packages/phlo-lineage/README.md) | Records which table was made from which. | [See what a table is built from](../guides/see-what-a-table-is-built-from.md) |
| [`phlo-openmetadata`](../../packages/phlo-openmetadata/README.md) | Sends descriptions of tables to OpenMetadata. | [Fill a data catalogue](../guides/fill-a-data-catalogue.md) |
| [`phlo-catalog-plugin`](../../packages/phlo-catalog-plugin/README.md) | Sends descriptions of tables to phlo-catalog. | [Fill a data catalogue](../guides/fill-a-data-catalogue.md) |

## Keep it safe

| Package | What it does | Guide |
| --- | --- | --- |
| [`phlo-oauth2-proxy`](../../packages/phlo-oauth2-proxy/README.md) | A sign-in page in front of the web pages. | [Secure the stack](../guides/secure-the-stack.md) |
| [`phlo-traefik`](../../packages/phlo-traefik/README.md) | One address for all web pages, with names instead of ports. | [Sign-in and permissions](auth-and-access.md#sign-in-with-your-companys-account) |
| [`phlo-openbao`](../../packages/phlo-openbao/README.md) | Keeps passwords in OpenBao or Vault. | [Manage secrets](../guides/manage-secrets.md) |

## For developers of phlo

Do not use these in production.

| Package | What it does |
| --- | --- |
| [`phlo-testing`](../../packages/phlo-testing/README.md) | Helpers for the tests of phlo's own packages. |
| [`phlo-observatory-example`](../../packages/phlo-observatory-example/README.md) | An example package. |

## Durable run-report support boundary

Observatory's **Run report** page (`/runs/report`) shows a report about one attempt of one run, which is kept after the run ends. The API serves it to people who may read it. It is at alpha maturity: its format can still change. Other pages about runs link to it, but are not the report.
