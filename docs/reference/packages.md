# Package reference

Package versions and classifications come from the bundled support manifest. Package READMEs contain package-specific implementation details.

Each package's support status (supported, preview, or development only), whether `phlo[defaults]` installs it, and its release-set version are on the generated [package support](package-support.md) page. Use the [support matrix](support-matrix.md) for current maturity, readiness, gates, and blockers.

## Package index

| Package | Area |
| --- | --- |
| `phlo` | Core CLI and runtime |
| `phlo-api` | API and Observatory integration |
| `phlo-core-plugins` | Core plugin implementations |
| `phlo-dagster` | Dagster orchestration |
| `phlo-dbt` | dbt transformations |
| `phlo-dlt` | DLT ingestion |
| `phlo-iceberg` | Iceberg table storage |
| `phlo-minio` | S3-compatible object storage |
| `phlo-nessie` | Nessie catalog |
| `phlo-observatory` | Run and platform UI |
| `phlo-observe-plugin` | Canonical observability integration |
| `phlo-pandera` | Data quality |
| `phlo-postgres` | Postgres service |
| `phlo-transform` | SQL transform capability |
| `phlo-trino` | Trino query engine |
| `phlo-alerting` | Alert destinations |
| `phlo-hasura` | Hasura API |
| `phlo-lineage` | Lineage |
| `phlo-oauth2-proxy` | OIDC proxy |
| `phlo-otel` | OpenTelemetry |
| `phlo-postgrest` | PostgREST API |
| `phlo-files` | Files as a source |
| `phlo-sling` | Sling replication |
| `phlo-traefik` | Reverse proxy |
| `phlo-airbyte` | Airbyte connections as ingestion assets |
| `phlo-airflow` | Apache Airflow orchestration |
| `phlo-dbos` | Runs on this machine without a server or Docker, or as one service of a pond or a lake |
| `phlo-fivetran` | Fivetran integration |
| `phlo-snowflake` | Snowflake query engine and warehouse connection |
| `phlo-bigquery` | BigQuery warehouse connection |
| `phlo-databricks` | Databricks warehouse connection |
| `phlo-alloy` | Telemetry collector |
| `phlo-clickhouse` | ClickHouse storage |
| `phlo-clickstack` | ClickHouse observability stack |
| `phlo-delta` | Delta Lake storage |
| `phlo-duckdb` | DuckDB query engine |
| `phlo-ducklake` | DuckLake local storage |
| `phlo-grafana` | Metrics dashboards |
| `phlo-kafka` | Kafka ingestion |
| `phlo-loki` | Log storage |
| `phlo-mcp` | MCP server |
| `phlo-openmetadata` | Metadata catalog |
| `phlo-polaris` | Polaris catalog |
| `phlo-prometheus` | Metrics storage |
| `phlo-rustfs` | S3-compatible object storage |
| `phlo-seaweedfs` | S3-compatible object storage, with or without Docker |
| `phlo-s3` | S3 bucket outside the stack |
| `phlo-gcs` | Google Cloud Storage bucket outside the stack |
| `phlo-azure` | Azure storage container outside the stack |
| `phlo-superset` | BI interface |
| `phlo-observatory-example` | Observatory example |
| `phlo-pgweb` | Postgres development UI |
| `phlo-testing` | First-party test harness |

## phlo

The core package provides the CLI, configuration, capability interfaces, plugin discovery, flow declarations, and public Python API. Install with `uv add phlo`. It defines no container service.

## phlo-api

Provides the API backend and Observatory API routes. Install with `uv add phlo-api`. It defines the `phlo-api` service. Settings class: `ApiSettings`.

## phlo-core-plugins

Provides core source, quality, and service plugin implementations. Install with `uv add phlo-core-plugins`. Settings are inherited from core providers.

## phlo-dagster

Provides Dagster asset discovery, execution, and the Dagster webserver and daemon services. Install with `uv add phlo-dagster`. Settings class: `DagsterSettings`.

## phlo-dbt

Provides dbt asset discovery and dbt CLI integration. Install with `uv add phlo-dbt`. Settings class: `DbtSettings`.

## phlo-dlt

Provides DLT ingestion assets, `phlo_ingestion`, and DLT runtime integration. Install with `uv add phlo-dlt`. Settings class: `DltSettings`.

## phlo-iceberg

Provides Iceberg table-store integration and PyIceberg configuration. Install with `uv add phlo-iceberg`. Settings class: `IcebergSettings`.

## phlo-minio

Provides MinIO service metadata and object-storage integration. Install with `uv add phlo-minio`. Settings class: `MinioSettings`. Services: `minio`, `minio-setup`.

## phlo-nessie

Provides Nessie catalog integration and catalog CLI commands. Install with `uv add phlo-nessie`. Settings class: `NessieSettings`. Service: `nessie`.

## phlo-observatory

Provides the API-backed Observatory UI, run views, Python extension contracts, and service metadata. The old frontend and browser-extension loader have been removed. Install with `uv add phlo-observatory`; `phlo-observatory[native]` adds Node.js, to run the web server without a container. Settings class: `ObservatorySettings`. Service: `observatory`.

## Durable run-report support boundary

Phlo API provides an authenticated durable per-run report at alpha maturity. Observatory projects it on the **Durable run reports** page (`/reports`) for an exact project, logical run, and attempt; pipeline run views are not that durable report, but link to it when the run carries Phlo run identity tags. The support registry records this capability under `phlo-observatory` and `phlo-api`. Authentication and route authorisation remain configuration and deployment concerns described in [Auth and access](auth-and-access.md).

## phlo-pandera

Provides Pandera schemas, quality checks, the Pandera provider, and quality Observatory extension support. Install with `uv add phlo-pandera`. It defines no default service. Settings are provider-local.

## phlo-postgres

Provides Postgres resources and service metadata. Install with `uv add phlo-postgres`; `phlo-postgres[native]` adds the PostgreSQL server itself, to run it without a container. Services: `postgres`, `postgres-volume-setup`, and `postgres-exporter`. Settings class: `PostgresSettings`.

## phlo-transform

Provides the `transform` asset and transformation providers, the `phlo transform` CLI, and typed access to native Phlo Transform workspaces. Materialises compiled models through the `phlo-transform` engine binary, which `phlo transform install` downloads into `.phlo/bin`. Install with `uv add phlo-transform`. Settings class: `TransformSettings`; environment names use the `PHLO_TRANSFORM_*` prefix.

## phlo-trino

Provides Trino query integration, shell support, and catalog generation. Install with `uv add phlo-trino`. Service: `trino`. Settings class: `TrinoSettings`.

## phlo-alerting

Provides alert destination integrations and the `alerts` CLI group. Install with `uv add phlo-alerting`. Support tier: supported. Settings class: `AlertingSettings`.

**Enable:** Install the package. **Settings:** Set destination settings under `PHLO_ALERT_*`. Alert destinations receive failure events from Dagster's alerting sensor.

## phlo-hasura

Provides Hasura API integration and the `hasura` CLI group. Install with `uv add phlo-hasura`. Support tier: supported. Settings are package-local.

**Enable:** Run `phlo services add --service hasura`. **Settings:** Set `HASURA_PORT`, default `8082`. Hasura exposes governed data and is not an asset execution provider.

## phlo-lineage

Provides lineage metadata and the `lineage` CLI group. Install with `uv add phlo-lineage`. Support tier: supported. Settings class: `LineageSettings`.

**Enable:** Install the package. **Settings:** Set `PHLO_LINEAGE_DB_URL` or use `DAGSTER_PG_DB_CONNECTION_STRING` for the lineage store. **Runs through Dagster as:** A hook consumer that records lineage from normal asset runs.

## phlo-oauth2-proxy

Provides OAuth2 Proxy service metadata for OIDC front-door access. Install with `uv add phlo-oauth2-proxy`. Support tier: supported.

**Enable:** Add the `proxy` profile after configuring the OIDC settings in its service manifest. **Settings:** OIDC settings are defined by the service manifest. OAuth2 Proxy protects HTTP entry points and is not an asset provider.

## phlo-otel

Provides OpenTelemetry configuration and instrumentation. Install with `uv add phlo-otel`. Support tier: supported.

**Enable:** Install the package. **Settings:** Set standard `OTEL_*` variables such as `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_SERVICE_NAME`. **Runs through Dagster as:** Instrumentation inside Dagster and provider processes.

## phlo-postgrest

Provides PostgREST API integration and service metadata. Install with `uv add phlo-postgrest`. Support tier: supported. Settings class: `PostgrestSettings`.

**Enable:** Run `phlo services add --service postgrest`. **Settings:** Set `POSTGREST_PORT`, default `3002`. PostgREST is an API surface and is not an asset provider.

## phlo-files

Catalogues files from folders, SFTP, object storage (S3, Azure, GCS) and IMAP inboxes, extracts their text and metadata into tables, and keeps lineage back to each file. Install with `uv add phlo-files`. Support tier: supported. Parsers plug in through the `phlo.file_parsers` entry point.

**Enable:** Install it and declare sources with `@phlo.ingest.files` or `phlo.ingest.files(...)` in workflows. **Settings:** Credentials are `${NAME}` references to project secrets. **Runs through Dagster as:** Two assets per source, `files_<name>` and `files_<name>_content`, launched by a change sensor, `cron=` or `phlo materialize`.

## phlo-sling

Provides Sling replication decorators, assets, and the `sling` CLI group. Install with `uv add phlo-sling`. Support tier: supported. Settings class: `SlingSettings`.

**Enable:** Install it and declare Sling assets in workflows. **Settings:** Use `SlingSettings` and the package environment settings. **Runs through Dagster as:** Sling assets launched by `phlo materialize` or `phlo backfill`. `phlo sling run` calls Sling directly for inspection or debugging.

## phlo-traefik

Provides Traefik reverse-proxy service metadata. Install with `uv add phlo-traefik`. Support tier: supported.

**Enable:** Add the `proxy` profile. **Settings:** Set `TRAEFIK_HTTP_PORT`, default `80`, and `TRAEFIK_DOMAIN`, default `phlo.localhost`. Traefik routes HTTP services and is not an asset provider.

## phlo-airbyte

Runs syncs of connections in an Airbyte you run yourself (`abctl`, Helm) or in Airbyte Cloud, and records what they land. Install with `uv add phlo-airbyte`. Support tier: preview. Settings class: `AirbyteSettings`.

**Enable:** Set `AIRBYTE_CLIENT_ID` and `AIRBYTE_CLIENT_SECRET` with `phlo secrets set`, set `AIRBYTE_API_URL` for a self-managed Airbyte, and declare connections with `phlo.ingest.airbyte(connection_id=..., tables=[...], group=...)`. phlo starts no Airbyte containers (ADR 0129). **Runs through Dagster as:** one asset per connection, `<group>/<name>`. The `phlo airbyte` group checks the sign-in, lists connections and runs one sync. See [Sync Airbyte connections](../guides/sync-airbyte-connections.md).

## phlo-airflow

Runs a project's assets, checks and schedules on Apache Airflow 3.4 in place of Dagster, through the orchestrator adapter interface (ADR 0123). Install with `uv add phlo-airflow` (or `phlo[airflow]`). Support tier: preview.

**Enable:** `phlo init <name> --orchestrator airflow`, or point an existing Airflow at the project with `phlo_dags()` in one DAG file. **Settings:** `AIRFLOW_PORT` (default `10016`); `PHLO_ORCHESTRATOR: airflow` in `phlo.yaml` picks it when both orchestrators are installed. **Runs as:** one DAG per asset (`phlo_<key>`) with its checks, cron schedule, retries and partitions; `phlo materialize` and `phlo status` start and read those DAG runs. See [Run phlo on Airflow](../guides/run-phlo-on-airflow.md).

## phlo-dbos

Runs a project's assets, checks and schedules in phlo's own processes through [DBOS](https://github.com/dbos-inc/dbos-transact-py), a library that checkpoints each step in a database, in place of Dagster (ADR 0136). Install with `uv add phlo-dbos` (or `phlo[dbos]`). Support tier: preview. Settings class: `DbosSettings`.

**Enable:** `phlo init <name> --stack puddle` (no Docker) or `--stack pond`, which start on it, or `--stack lake --orchestrator dbos`; a pond and a lake add the `dbos-worker` service; `PHLO_ORCHESTRATOR: dbos` in `phlo.yaml` picks it when several orchestrators are installed. **Settings:** `PHLO_DBOS_DATABASE_URL` (default: a SQLite file at `.phlo/dbos/runs.sqlite`), `PHLO_DBOS_MAX_CONCURRENCY` (default `8`), `PHLO_DBOS_MAX_LAUNCHES` (default `4`), `PHLO_DBOS_HISTORY_DAYS` (default `90`). **Runs as:** `phlo materialize` runs assets in its own process; `phlo worker` runs schedules, watches, alerts and retention, and publishes under Write-Audit-Publish. On a pond and a lake both run in `dbos-worker`. See [Run phlo without Docker on DBOS](../guides/run-phlo-on-dbos.md).

## phlo-fivetran

Runs or records syncs of connections set up in Fivetran and records the tables they land. Install with `uv add phlo-fivetran` (or `phlo[fivetran]`). Support tier: preview. Settings class: `FivetranSettings`.

**Enable:** Install it, set `FIVETRAN_API_KEY` and `FIVETRAN_API_SECRET` with `phlo secrets set`, and declare connections with `@phlo.ingest.fivetran("<connection id>")` or the Sources page. **Settings:** `FIVETRAN_API_URL` (default `https://api.fivetran.com`), `FIVETRAN_POLL_INTERVAL_SECONDS` (default `15`). **Runs through Dagster as:** one asset per connection, `fivetran_<name>`, started by `cron=`, `phlo materialize`, or (with `schedule="fivetran"`) a sensor that records Fivetran's own syncs. The `phlo fivetran` group lists connections and their tables.

## phlo-snowflake

Makes a Snowflake account the project's query engine through the Snowflake SQL API, so the Query page and quality checks run there and phlo-transform builds models in it. Install with `uv add phlo-snowflake` (or `phlo[snowflake]`). Support tier: preview. Settings class: `SnowflakeSettings`.

**Enable:** Install it, set `capabilities.defaults.query_engine: snowflake` in `phlo.yaml`, set `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_WAREHOUSE` and `SNOWFLAKE_DATABASE`, and store one credential with `phlo secrets set`: `SNOWFLAKE_TOKEN` (programmatic access token) or `SNOWFLAKE_PRIVATE_KEY` (key-pair authentication; or `SNOWFLAKE_PRIVATE_KEY_FILE`). **Settings:** also `SNOWFLAKE_SCHEMA`, `SNOWFLAKE_ROLE`, and `SNOWFLAKE_ENDPOINT` for a private link or an emulator. **Runs through Dagster as:** no assets of its own; transform assets build in Snowflake when phlo-transform is the transformation provider.

**As a connection:** `type: snowflake` under `connections:` in `phlo.yaml` (`account`, `user`, optional `warehouse`, `database`, `schema`, `role`, `host`, and one of `token`, `private_key` or `password`). Sling, dlt and `connection://` export destinations use it; see [Read from and deliver to warehouses](../guides/connect-warehouses.md).

## phlo-bigquery

BigQuery as a warehouse that Sling and dlt read from and exports deliver to. Install with `uv add phlo-bigquery` (or `phlo[bigquery]`). Support tier: preview.

**Enable:** `type: bigquery` under `connections:` in `phlo.yaml`: `project`, optional `dataset`, `location` and `bucket` (Sling's bulk staging bucket), and one of `key` (a service account key, from `phlo secrets set`), `key_file` or `application_default: true`. **Runs through Dagster as:** no assets of its own; `@phlo.ingest.sling` and `@phlo.ingest.dlt` assets read through the connection. See [Read from and deliver to warehouses](../guides/connect-warehouses.md).

## phlo-databricks

A Databricks SQL warehouse that Sling and dlt read from and exports deliver to. Install with `uv add phlo-databricks` (or `phlo[databricks]`). Support tier: preview.

**Enable:** `type: databricks` under `connections:` in `phlo.yaml`: `host`, `http_path`, optional `catalog` and `schema`, and either `token` or `client_id` with `client_secret` (a service principal). **Runs through Dagster as:** no assets of its own; `@phlo.ingest.sling` and `@phlo.ingest.dlt` assets read through the connection. See [Read from and deliver to warehouses](../guides/connect-warehouses.md).

## phlo-alloy

Provides Alloy telemetry collector service metadata. Install with `uv add phlo-alloy`. Support tier: preview.

**Enable:** Add the observability profile. **Settings:** Set `ALLOY_PORT`, default `12345`. Alloy receives and routes telemetry. It is not an asset provider.

## phlo-clickhouse

Provides ClickHouse integration and the `clickhouse` CLI group. Install with `uv add phlo-clickhouse`. Support tier: supported optional. Settings class: `ClickHouseSettings`. Services: `clickhouse`, `clickhouse-setup`.

**Enable:** Run `phlo services add --service clickhouse`. **Settings:** Set `CLICKHOUSE_HTTP_PORT`, `CLICKHOUSE_NATIVE_PORT`, and `CLICKHOUSE_METRICS_PORT` through `ClickHouseSettings`. **Runs through Dagster as:** ClickHouse assets launched by Dagster. The `phlo clickhouse` group is for direct inspection.

## phlo-clickstack

Provides ClickStack observability service metadata and CLI integration. Install with `uv add phlo-clickstack`. Support tier: supported optional.

**Enable:** Add the observability profile. **Settings:** Set `CLICKSTACK_PORT`, `CLICKSTACK_HTTP_PORT`, or `CLICKSTACK_NATIVE_PORT` as needed. ClickStack receives observability data and is not an asset provider.

## phlo-delta

Provides Delta Lake integration. Install with `uv add phlo-delta`. Support tier: supported optional. Settings class: `DeltaSettings`.

**Enable:** Install the package and configure its provider capability. **Settings:** Use `DeltaSettings` values from the package settings module. **Runs through Dagster as:** Delta assets declared by a provider workflow.

## phlo-duckdb

Provides DuckDB as the `query_engine` and `read_only_query` capabilities and the `duckdb` CLI group. Install with `uv add "phlo-duckdb[dbt]"`. Support tier: supported. Settings class: `DuckDBSettings`.

**Enable:** Set `capabilities.defaults.query_engine: duckdb` with a table store DuckDB can attach (DuckLake). **Settings:** `DUCKDB_THREADS`, `DUCKDB_MEMORY_LIMIT`, `DUCKDB_EXTENSION_DIRECTORY`, `DUCKDB_DBT_THREADS`. **Runs through Dagster as:** dbt models on dbt-duckdb and quality checks; queries run in-process, with no service.

## phlo-ducklake

Provides DuckLake as the `table_store`, `catalog` and `catalog_scanner` capabilities. Install with `uv add phlo-ducklake`. Support tier: supported. Settings class: `DuckLakeSettings`.

**Enable:** `phlo init --stack puddle` or `--stack pond`, or set `table_store: ducklake` and `catalog: ducklake`. **Settings:** `DUCKLAKE_CATALOG`, `DUCKLAKE_METADATA_SCHEMA`, `DUCKLAKE_DATA_PATH`, `DUCKLAKE_CATALOG_NAME`, `DUCKLAKE_DEFAULT_NAMESPACE`. **Runs through Dagster as:** ingestion writes on local Parquet; no service.

## phlo-grafana

Provides Grafana dashboard service metadata. Install with `uv add phlo-grafana`. Support tier: preview. Service: `grafana`.

**Enable:** Add the observability profile. **Settings:** Set `GRAFANA_PORT`, default `3003`. Grafana displays metrics and dashboards and is not an asset provider.

## phlo-kafka

Provides Kafka ingestion, checkpoint lifecycle, and the `kafka` CLI group. Install with `uv add phlo-kafka`. Support tier: preview. Settings class: `KafkaSettings`.

**Enable:** Run `phlo services add --service kafka`. **Settings:** Set `KAFKA_PORT`, default `10021`, through `KafkaSettings`. **Runs through Dagster as:** Kafka ingestion assets launched by Dagster. The `phlo kafka` group forwards provider arguments directly.

## phlo-loki

Provides Loki log-storage service metadata. Install with `uv add phlo-loki`. Support tier: preview. Service: `loki`.

**Enable:** Add the observability profile. **Settings:** Set `LOKI_PORT`, default `3100`. Loki stores logs and is not an asset provider.

## phlo-mcp

Provides the MCP server, tools, prompts, and package documentation resources. Install with `uv add phlo-mcp`. Support tier: supported optional.

**Enable:** Enable the MCP service through its service definition. **Settings:** Configure the endpoint and client authentication in the service settings. MCP exposes read-only project and runtime resources and does not run assets.

## phlo-observe-plugin

Provides hook translation, Dagster run sensors, and provider instrumentation for Observatory. Install with `uv add phlo-observe-plugin`. Support tier: supported. See the package README for integration and service details.

**Enable:** Add the `phlo-observer` service. **Settings:** Set `PHLO_OBSERVER_PORT`, `PHLO_OBSERVER_DATABASE_URL`, and the ingest, read, and admin token settings. **Runs through Dagster as:** A consumer of Dagster and hook events rather than an asset definition provider.

## phlo-openmetadata

Provides OpenMetadata catalog integration and the `openmetadata` CLI group. Install with `uv add phlo-openmetadata`. Support tier: preview. Settings class: `OpenMetadataSettings`.

**Enable:** Run `phlo services add --service openmetadata`. **Settings:** Set `OPENMETADATA_PORT`, `OPENMETADATA_ADMIN_PORT`, `OPENMETADATA_DB_PORT`, and `OPENMETADATA_ES_PORT` through `OpenMetadataSettings`. **Runs through Dagster as:** A metadata provider consuming Dagster and hook events. The CLI is for direct catalog inspection.

## phlo-polaris

Provides Polaris snapshot-promotion catalog integration. Install with `uv add phlo-polaris`. Support tier: preview. Settings class: `PolarisSettings`.

**Enable:** Run `phlo services add --service polaris`. **Settings:** Set `POLARIS_PORT`, default `10018`, through `PolarisSettings`. **Runs through Dagster as:** The catalog promotion capability used by Dagster WAP runs. Polaris is not a query engine.

## phlo-prometheus

Provides Prometheus metrics service metadata. Install with `uv add phlo-prometheus`. Support tier: preview. Service: `prometheus`.

**Enable:** Add the observability profile. **Settings:** Set `PROMETHEUS_PORT`, default `9090`. Prometheus stores metrics emitted by instrumented runs and is not an asset provider.

## phlo-rustfs

Provides RustFS object-storage integration and service metadata. Install with `uv add phlo-rustfs`. Support tier: supported optional. Settings class: `RustfsSettings`. Services: `rustfs`, `rustfs-setup`.

**Enable:** Run `phlo services add --service rustfs`. **Settings:** Set `RUSTFS_API_PORT`, default `9000`, and `RUSTFS_CONSOLE_PORT`, default `9001`, through `RustfsSettings`. **Runs through Dagster as:** Object storage used by provider assets.

## phlo-seaweedfs

Provides SeaweedFS object storage (`weed mini`) and service metadata. Install with `uv add phlo-seaweedfs`. Support tier: preview. Settings class: `SeaweedfsSettings`. Services: `seaweedfs`.

**Enable:** Add `seaweedfs` to `services.enabled` in `phlo.yaml`, which puts it in place of MinIO, or run it without Docker with `phlo services start --native --service seaweedfs` once the `weed` binary is installed. **Settings:** Set `SEAWEEDFS_S3_PORT`, default `8333`, through `SeaweedfsSettings`. **Runs through Dagster as:** Object storage used by provider assets.

## phlo-s3

Keeps tables and staged files in an Amazon S3 bucket or an S3-compatible service outside the stack, in place of MinIO. Install with `uv add "phlo[s3]"`. Support tier: supported optional. Service: `s3` (external, no container). Object store capability: `s3`.

**Enable:** Run `phlo init --object-store s3://bucket/prefix --region <region>`, or add an `object_store:` block with `provider: s3` to `phlo.yaml`. **Settings:** `location`, `region`, `endpoint` and `path_style` in that block; the credentials are the project secrets `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`. **Runs through Dagster as:** Object storage used by provider assets. See [Keep tables in your own bucket](../guides/keep-tables-in-your-bucket.md).

## phlo-gcs

Keeps tables and staged files in a Google Cloud Storage bucket outside the stack, in place of MinIO. Install with `uv add "phlo[gcs]"`. Support tier: supported optional. Service: `gcs` (external, no container). Object store capability: `gcs`.

**Enable:** Run `phlo init --object-store gs://bucket/prefix`, or add an `object_store:` block with `provider: gcs` to `phlo.yaml`. **Settings:** `location`, `project`, `endpoint` and `credentials` (`key` or `none`) in that block; the service account's JSON key is the project secret `GCS_SERVICE_ACCOUNT_KEY`. **Runs through Dagster as:** Object storage used by provider assets. See [Keep tables in your own bucket](../guides/keep-tables-in-your-bucket.md).

## phlo-azure

Keeps tables and staged files in an Azure storage container outside the stack, in place of MinIO. Install with `uv add "phlo[azure]"`. Support tier: supported optional. Service: `azure` (external, no container). Object store capability: `azure`.

**Enable:** Run `phlo init --object-store abfss://container@account.dfs.core.windows.net/prefix`, or add an `object_store:` block with `provider: azure` to `phlo.yaml`. **Settings:** `location` in that block; the storage account's access key is the project secret `AZURE_STORAGE_ACCOUNT_KEY`. **Runs through Dagster as:** Object storage used by provider assets. See [Keep tables in your own bucket](../guides/keep-tables-in-your-bucket.md).

## phlo-superset

Provides Superset BI service metadata and integration. Install with `uv add phlo-superset`. Support tier: supported optional. Settings class: `SupersetSettings`.

**Enable:** Run `phlo services add --service superset`. **Settings:** Set `SUPERSET_PORT`, default `8088` in the service manifest. Superset queries published data and is not an asset provider.

## phlo-observatory-example

Provides an Observatory example extension. Install with `uv add phlo-observatory-example`. Support tier: development-only.

## phlo-pgweb

Provides the pgweb development service. Install with `uv add phlo-pgweb`. Support tier: development-only.

**Enable:** Run `phlo services add --service pgweb`. **Settings:** Set `PGWEB_PORT`, default `8081`. pgweb is a development database UI and is not an asset provider.

## phlo-testing

Provides the first-party testing harness used by packages and repository test suites. Install with `uv add phlo-testing`. Support tier: development-only.

**Enable:** Install the package in a development environment. **Settings:** The testing helpers use project test configuration. Its helpers execute tests and do not create production Dagster runs.

## Package contributions and READMEs

| Package | Contributions | README |
| --- | --- | --- |
| `phlo` | CLI, configuration, APIs | [README](../../README.md) |
| `phlo-api` | API routes and service | [README](../../packages/phlo-api/README.md) |
| `phlo-core-plugins` | Core capabilities | [README](../../packages/phlo-core-plugins/README.md) |
| `phlo-dagster` | Orchestrator, assets, services | [README](../../packages/phlo-dagster/README.md) |
| `phlo-dbt` | dbt assets and CLI | [README](../../packages/phlo-dbt/README.md) |
| `phlo-dlt` | DLT assets and ingestion | [README](../../packages/phlo-dlt/README.md) |
| `phlo-iceberg` | Catalog and table storage | [README](../../packages/phlo-iceberg/README.md) |
| `phlo-minio` | Object storage and services | [README](../../packages/phlo-minio/README.md) |
| `phlo-nessie` | Catalog and CLI | [README](../../packages/phlo-nessie/README.md) |
| `phlo-observatory` | UI, routes, and service | [README](../../packages/phlo-observatory/README.md) |
| `phlo-pandera` | Quality checks and assets | [README](../../packages/phlo-pandera/README.md) |
| `phlo-postgres` | Resources and service | [README](../../packages/phlo-postgres/README.md) |
| `phlo-trino` | Query engine and CLI | [README](../../packages/phlo-trino/README.md) |
| `phlo-alerting` | Alerts CLI and destinations | [README](../../packages/phlo-alerting/README.md) |
| `phlo-hasura` | Hasura CLI and service | [README](../../packages/phlo-hasura/README.md) |
| `phlo-lineage` | Lineage CLI and metadata | [README](../../packages/phlo-lineage/README.md) |
| `phlo-oauth2-proxy` | OAuth2 Proxy service | [README](../../packages/phlo-oauth2-proxy/README.md) |
| `phlo-otel` | Telemetry instrumentation | [README](../../packages/phlo-otel/README.md) |
| `phlo-postgrest` | PostgREST API and service | [README](../../packages/phlo-postgrest/README.md) |
| `phlo-files` | File catalogue and parsers | [README](../../packages/phlo-files/README.md) |
| `phlo-sling` | Replication assets and CLI | [README](../../packages/phlo-sling/README.md) |
| `phlo-traefik` | Reverse-proxy service | [README](../../packages/phlo-traefik/README.md) |
| `phlo-transform` | SQL transform capability | [README](../../packages/phlo-transform/README.md) |
| `phlo-airbyte` | Airbyte CLI and integration | [README](../../packages/phlo-airbyte/README.md) |
| `phlo-airflow` | Orchestrator, DAGs, services, CLI | [README](../../packages/phlo-airflow/README.md) |
| `phlo-dbos` | Orchestrator, worker, CLI | [README](../../packages/phlo-dbos/README.md) |
| `phlo-fivetran` | Fivetran syncs and CLI | [README](../../packages/phlo-fivetran/README.md) |
| `phlo-snowflake` | Snowflake query engine | [README](../../packages/phlo-snowflake/README.md) |
| `phlo-alloy` | Telemetry service | [README](../../packages/phlo-alloy/README.md) |
| `phlo-clickhouse` | ClickHouse CLI and service | [README](../../packages/phlo-clickhouse/README.md) |
| `phlo-clickstack` | ClickStack CLI and service | [README](../../packages/phlo-clickstack/README.md) |
| `phlo-delta` | Delta storage | [README](../../packages/phlo-delta/README.md) |
| `phlo-duckdb` | DuckDB query engine and CLI | [README](../../packages/phlo-duckdb/README.md) |
| `phlo-ducklake` | DuckLake local storage | [README](../../packages/phlo-ducklake/README.md) |
| `phlo-grafana` | Grafana service and UI | [README](../../packages/phlo-grafana/README.md) |
| `phlo-kafka` | Kafka CLI and ingestion | [README](../../packages/phlo-kafka/README.md) |
| `phlo-loki` | Loki service | [README](../../packages/phlo-loki/README.md) |
| `phlo-mcp` | MCP tools and resources | [README](../../packages/phlo-mcp/README.md) |
| `phlo-observe-plugin` | Observatory hooks | No README |
| `phlo-openmetadata` | Metadata CLI and integration | [README](../../packages/phlo-openmetadata/README.md) |
| `phlo-polaris` | Catalog integration | [README](../../packages/phlo-polaris/README.md) |
| `phlo-prometheus` | Prometheus service | [README](../../packages/phlo-prometheus/README.md) |
| `phlo-rustfs` | Object storage and service | [README](../../packages/phlo-rustfs/README.md) |
| `phlo-seaweedfs` | Object storage and service | [README](../../packages/phlo-seaweedfs/README.md) |
| `phlo-s3` | Object storage outside the stack | [README](../../packages/phlo-s3/README.md) |
| `phlo-gcs` | Object storage outside the stack | [README](../../packages/phlo-gcs/README.md) |
| `phlo-azure` | Object storage outside the stack | [README](../../packages/phlo-azure/README.md) |
| `phlo-superset` | BI service and UI | [README](../../packages/phlo-superset/README.md) |
| `phlo-observatory-example` | Observatory example extension | [README](../../packages/phlo-observatory-example/README.md) |
| `phlo-pgweb` | Postgres development UI | [README](../../packages/phlo-pgweb/README.md) |
| `phlo-testing` | Test harness | [README](../../packages/phlo-testing/README.md) |
