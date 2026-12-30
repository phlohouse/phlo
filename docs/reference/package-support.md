# Package support

<!-- Generated from registry/support/v1.json by scripts/generate_reference_docs.py. Do not edit this page directly. -->

Every `phlo-*` package has one of three support statuses. Use this page to decide which packages to rely on.

phlo `0.20.0` is `alpha` and production readiness is `false`, so a supported package is the v1 target, not yet a 1.0 promise. The [support matrix](support-matrix.md) has the gates and blockers behind each status, and the [package reference](packages.md) explains what each package does and how to enable it.

**Comes with** names the [stacks](../guides/choose-your-stack.md) whose new projects have the package. **Part of** is the v1 scope: `core` packages are in the v1 core profile, `optional` packages are opt-in, and `outside v1` packages are not part of the v1 boundary. **Version** is the version in the current release set.

| Status | Packages |
| --- | --- |
| [Supported](#supported) | 38 |
| [Preview](#preview) | 20 |
| [Development only](#development-only) | 2 |

## Supported

phlo intends to keep these working across 1.x releases. The release gates, golden path, and upgrade checks cover them. While phlo is alpha they can still change before 1.0.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo` | Core CLI, configuration, capabilities, and runtime | every stack | core | 0.20.0 |
| `phlo-alerting` | Alerting destinations and hooks for phlo | every stack | core | 0.19.0 |
| `phlo-api` | phlo API - Backend service exposing phlo internals to Observatory | every stack | core | 0.20.0 |
| `phlo-core-plugins` | The parts of phlo that every project uses | every stack | core | 0.17.0 |
| `phlo-dagster` | Dagster for phlo | lake | core | 0.20.0 |
| `phlo-dbt` | dbt for phlo | every stack | core | 0.19.0 |
| `phlo-dlt` | Load data with dlt, for phlo | every stack | core | 0.19.0 |
| `phlo-duckdb` | DuckDB for phlo: queries run in the same process, on the project's tables | puddle, pond | optional | 0.2.0 |
| `phlo-ducklake` | DuckLake tables and catalogue for phlo: tables as Parquet on local disk or in an S3 bucket | puddle, pond | optional | 0.2.0 |
| `phlo-iceberg` | Iceberg tables for phlo | lake | core | 0.19.0 |
| `phlo-minio` | MinIO for phlo | lake | core | 0.19.0 |
| `phlo-monitor` | The screen of `phlo monitor`: a live terminal view of a phlo lakehouse's services, assets, jobs and runs | every stack | core | 0.1.0 |
| `phlo-nessie` | Nessie for phlo | lake | core | 0.19.0 |
| `phlo-oauth2-proxy` | oauth2-proxy for phlo | every stack | core | 0.19.0 |
| `phlo-observatory` | Observatory - Data platform UI (bundled with phlo core) | every stack | core | 0.20.0 |
| `phlo-observe-plugin` | phlo-observe SDK integration and phlo-observer service for phlo | every stack | core | 0.3.0 |
| `phlo-openbao` | OpenBao (and HashiCorp Vault) secret backend for phlo: keep a project's secrets in a KV v2 engine | every stack | core | 0.2.0 |
| `phlo-pandera` | Quality checks and schema utilities for phlo | every stack | core | 0.18.0 |
| `phlo-postgres` | PostgreSQL for phlo | every stack | core | 0.19.0 |
| `phlo-transform` | Build tables from SQL files with the phlo-transform engine, for phlo | puddle, pond | core | 0.3.0 |
| `phlo-trino` | Trino for phlo | lake | core | 0.19.0 |
| `phlo-azure` | Azure Storage as a phlo project's object store | none | optional | 0.1.0 |
| `phlo-clickhouse` | ClickHouse for phlo | none | optional | 0.17.0 |
| `phlo-clickstack` | ClickStack for phlo | none | optional | 0.17.0 |
| `phlo-delta` | Delta Lake tables for phlo | none | optional | 0.19.0 |
| `phlo-files` | Files as a phlo source: catalogue files from folders, object storage, SFTP and email, extract their text and rows, and reload them when they change | none | optional | 0.2.0 |
| `phlo-gcs` | Google Cloud Storage as a phlo project's object store | none | optional | 0.1.0 |
| `phlo-hasura` | Hasura for phlo | none | optional | 0.18.0 |
| `phlo-lineage` | Lineage tracking and visualization for phlo | none | optional | 0.17.0 |
| `phlo-mcp` | MCP server for phlo observability and lakehouse operations | none | optional | 0.18.0 |
| `phlo-otel` | OpenTelemetry traces and metrics for phlo | none | optional | 0.17.0 |
| `phlo-pgweb` | pgweb for phlo | none | optional | 0.17.0 |
| `phlo-postgrest` | PostgREST for phlo | none | optional | 0.17.0 |
| `phlo-rustfs` | RustFS for phlo | none | optional | 0.17.0 |
| `phlo-s3` | Amazon S3 (or an S3-compatible service) as a phlo project's object store | none | optional | 0.1.0 |
| `phlo-sling` | Copy tables from a database with Sling, for phlo | none | optional | 0.17.0 |
| `phlo-superset` | Apache Superset for phlo | none | optional | 0.17.0 |
| `phlo-traefik` | Traefik for phlo | none | optional | 0.17.0 |

## Preview

These work and have tests, but sit outside the v1 guarantee. Their behaviour, settings, or services can change in any release, and the release gates do not cover them.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo-dbos` | DBOS orchestrator for phlo: durable runs, schedules and recovery without a server or Docker | puddle, pond | outside v1 | 0.1.0 |
| `phlo-seaweedfs` | SeaweedFS for phlo | pond | optional | 0.1.0 |
| `phlo-airbyte` | Run Airbyte connection syncs (self-managed or Cloud) as phlo ingestion assets | none | outside v1 | 0.17.0 |
| `phlo-airflow` | Apache Airflow orchestrator for phlo: run a project's assets, checks and schedules as Airflow DAGs | none | outside v1 | 0.1.0 |
| `phlo-alloy` | Grafana Alloy for phlo | none | optional | 0.17.0 |
| `phlo-bigquery` | BigQuery as a warehouse phlo pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-catalog-plugin` | phlo-catalog for phlo: the service, and what sends it the tables | none | outside v1 | 0.2.0 |
| `phlo-databricks` | Databricks SQL warehouses as a warehouse phlo pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-fivetran` | Fivetran connections as phlo ingestion assets: start or record syncs, wait for them, and record the tables they land | none | outside v1 | 0.2.0 |
| `phlo-github` | GitHub Issues for phlo: make an issue from a problem or a request | none | outside v1 | 0.1.0 |
| `phlo-grafana` | Grafana for phlo | none | optional | 0.19.0 |
| `phlo-jira` | Jira for phlo: make an issue from a problem or a request | none | outside v1 | 0.1.0 |
| `phlo-kafka` | Load data from Kafka, for phlo | none | outside v1 | 0.19.0 |
| `phlo-loki` | Grafana Loki for phlo | none | optional | 0.17.0 |
| `phlo-openmetadata` | OpenMetadata integration for phlo | none | outside v1 | 0.17.0 |
| `phlo-polaris` | The Apache Polaris catalogue for phlo | none | outside v1 | 0.19.0 |
| `phlo-prometheus` | Prometheus for phlo | none | optional | 0.17.0 |
| `phlo-reports` | Reports for phlo: Markdown and SQL files that become pages of charts and tables, built again after their tables load | none | outside v1 | 0.1.0 |
| `phlo-snowflake` | Snowflake as a phlo query engine and a warehouse pipelines read from and write to | none | outside v1 | 0.1.0 |
| `phlo-stencil` | Excel workbooks for phlo: load the cells and tables of a workbook into typed tables, as a stencil says where they are | none | outside v1 | 0.1.0 |

## Development only

These are for local development, examples, and tests. Do not deploy them.

| Package | What it provides | Comes with | Part of | Version |
| --- | --- | --- | --- | --- |
| `phlo-observatory-example` | An example of a package that adds a page to Observatory | none | outside v1 | 0.17.0 |
| `phlo-testing` | Testing utilities for phlo | none | outside v1 | 0.18.0 |
