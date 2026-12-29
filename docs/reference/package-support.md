# Package support

<!-- Generated from registry/support/v1.json by scripts/generate_reference_docs.py. Do not edit this page directly. -->

Every `phlo-*` package has one of three support statuses. Use this page to decide which packages to rely on.

Phlo `0.20.0` is `alpha` and production readiness is `false`, so a supported package is the v1 target, not yet a 1.0 promise. The [support matrix](support-matrix.md) has the gates and blockers behind each status, and the [package reference](packages.md) explains what each package does and how to enable it.

**Comes with** names the [stacks](../guides/choose-your-stack.md) whose new projects have the package. **Part of** is the v1 scope: `core` packages are in the v1 core profile, `optional` packages are opt-in, and `outside v1` packages are not part of the v1 boundary. **Version** is the version in the current release set.

| Status | Packages |
| --- | --- |
| [Supported](#supported) | 38 |
| [Preview](#preview) | 18 |
| [Development only](#development-only) | 2 |

## Supported

Phlo intends to keep these working across 1.x releases. The release gates, golden path, and upgrade checks cover them. While Phlo is alpha they can still change before 1.0.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo` | Core CLI, configuration, capabilities, and runtime | every stack | core | 0.20.0 |
| `phlo-alerting` | Alerting destinations and hooks for Phlo | every stack | core | 0.19.0 |
| `phlo-api` | Phlo API - Backend service exposing Phlo internals to Observatory | every stack | core | 0.20.0 |
| `phlo-core-plugins` | Core plugin package for Phlo | every stack | core | 0.17.0 |
| `phlo-dagster` | Dagster service plugin for Phlo | lake | core | 0.20.0 |
| `phlo-dbt` | dbt integration capability plugin for Phlo | every stack | core | 0.19.0 |
| `phlo-dlt` | DLT ingestion engine capability plugin for Phlo | every stack | core | 0.19.0 |
| `phlo-duckdb` | DuckDB query-engine plugin for Phlo: queries run in-process on the table store | puddle, pond | optional | 0.2.0 |
| `phlo-ducklake` | DuckLake table-store and catalogue plugin for Phlo: tables as Parquet on local disk or in an S3 bucket | puddle, pond | optional | 0.2.0 |
| `phlo-iceberg` | Iceberg table-store capability plugin for Phlo | lake | core | 0.19.0 |
| `phlo-minio` | MinIO service plugin for Phlo | lake | core | 0.19.0 |
| `phlo-monitor` | The screen of `phlo monitor`: a live terminal view of a phlo lakehouse's services, assets, jobs and runs | every stack | core | 0.1.0 |
| `phlo-nessie` | Nessie service plugin for Phlo | lake | core | 0.19.0 |
| `phlo-oauth2-proxy` | oauth2-proxy service plugin for Phlo | every stack | core | 0.19.0 |
| `phlo-observatory` | Phlo Observatory - Data platform UI (bundled with phlo core) | every stack | core | 0.20.0 |
| `phlo-observe-plugin` | phlo-observe SDK integration and phlo-observer service for Phlo | every stack | core | 0.3.0 |
| `phlo-openbao` | OpenBao (and HashiCorp Vault) secret backend for Phlo: keep a project's secrets in a KV v2 engine | every stack | core | 0.2.0 |
| `phlo-pandera` | Quality checks and schema utilities for Phlo | every stack | core | 0.18.0 |
| `phlo-postgres` | Postgres service plugin for Phlo | every stack | core | 0.19.0 |
| `phlo-transform` | SQL transformation capability provider for Phlo, backed by the Phlo Transform engine | puddle, pond | core | 0.3.0 |
| `phlo-trino` | Trino service plugin for Phlo | lake | core | 0.19.0 |
| `phlo-azure` | Azure Storage as a Phlo project's object store | none | optional | 0.1.0 |
| `phlo-clickhouse` | ClickHouse service and resource plugin for Phlo | none | optional | 0.17.0 |
| `phlo-clickstack` | clickstack service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-delta` | Delta Lake table-store capability plugin for Phlo | none | optional | 0.19.0 |
| `phlo-files` | Files as a Phlo source: catalogue files from folders, object storage, SFTP and email, extract their text and rows, and reload them when they change | none | optional | 0.2.0 |
| `phlo-gcs` | Google Cloud Storage as a Phlo project's object store | none | optional | 0.1.0 |
| `phlo-hasura` | hasura service plugin for Phlo | none | optional | 0.18.0 |
| `phlo-lineage` | Lineage tracking and visualization for Phlo | none | optional | 0.17.0 |
| `phlo-mcp` | MCP server for Phlo observability and lakehouse operations | none | optional | 0.18.0 |
| `phlo-otel` | OpenTelemetry traces and metrics for Phlo | none | optional | 0.17.0 |
| `phlo-pgweb` | pgweb service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-postgrest` | postgrest service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-rustfs` | RustFS service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-s3` | Amazon S3 (or an S3-compatible service) as a Phlo project's object store | none | optional | 0.1.0 |
| `phlo-sling` | Sling replication ingestion provider for Phlo | none | optional | 0.17.0 |
| `phlo-superset` | superset service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-traefik` | Traefik service plugin for Phlo | none | optional | 0.17.0 |

## Preview

These work and have tests, but sit outside the v1 guarantee. Their behaviour, settings, or services can change in any release, and the release gates do not cover them.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo-dbos` | DBOS orchestrator for Phlo: durable runs, schedules and recovery without a server or Docker | puddle, pond | outside v1 | 0.1.0 |
| `phlo-seaweedfs` | SeaweedFS service plugin for Phlo | pond | optional | 0.1.0 |
| `phlo-airbyte` | Run Airbyte connection syncs (self-managed or Cloud) as Phlo ingestion assets | none | outside v1 | 0.17.0 |
| `phlo-airflow` | Apache Airflow orchestrator for Phlo: run a project's assets, checks and schedules as Airflow DAGs | none | outside v1 | 0.1.0 |
| `phlo-alloy` | alloy service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-bigquery` | BigQuery as a warehouse Phlo pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-catalog-plugin` | phlo-catalog service wiring, hook consumer, ADR 0072 schema, and CLI for Phlo | none | outside v1 | 0.2.0 |
| `phlo-databricks` | Databricks SQL warehouses as a warehouse Phlo pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-fivetran` | Fivetran connections as Phlo ingestion assets: start or record syncs, wait for them, and record the tables they land | none | outside v1 | 0.2.0 |
| `phlo-grafana` | grafana service plugin for Phlo | none | optional | 0.19.0 |
| `phlo-kafka` | Kafka ingestion service plugin for Phlo | none | outside v1 | 0.19.0 |
| `phlo-loki` | loki service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-openmetadata` | OpenMetadata integration for Phlo | none | outside v1 | 0.17.0 |
| `phlo-polaris` | Apache Polaris catalog service plugin for Phlo | none | outside v1 | 0.19.0 |
| `phlo-prometheus` | prometheus service plugin for Phlo | none | optional | 0.17.0 |
| `phlo-reports` | Reports for Phlo: Markdown and SQL files that become pages of charts and tables, built again after their tables load | none | outside v1 | 0.1.0 |
| `phlo-snowflake` | Snowflake as a Phlo query engine and a warehouse pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-stencil` | Excel workbooks for Phlo: load the cells and tables of a workbook into typed tables, as a stencil says where they are | none | outside v1 | 0.1.0 |

## Development only

These are for local development, examples, and tests. Do not deploy them.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo-observatory-example` | Example Observatory extension plugin | none | outside v1 | 0.17.0 |
| `phlo-testing` | Testing utilities for Phlo | none | outside v1 | 0.18.0 |
