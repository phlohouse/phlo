## [Unreleased]

## [phlo 0.21.0 + 53 packages] - 2026-12-19

### Added
- phlo: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo: let phlo.yaml declare query users that are not services ([#1549](https://github.com/phlohouse/phlo/issues/1549))
- phlo: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo: let people sign in to Trino through the identity provider ([#1575](https://github.com/phlohouse/phlo/issues/1575))
- phlo: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo: launch a WAP run for an asset selection ([#1591](https://github.com/phlohouse/phlo/issues/1591))
- phlo: keep cron and watch running with WAP enabled ([#1592](https://github.com/phlohouse/phlo/issues/1592))
- phlo: let phlo materialize wait for a WAP run to be published ([#1593](https://github.com/phlohouse/phlo/issues/1593))
- phlo: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo: connect to an Airbyte you run instead of bundling one ([#1607](https://github.com/phlohouse/phlo/issues/1607))
- phlo: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo: run agent review and maintenance in GitHub Actions with opencode ([#1616](https://github.com/phlohouse/phlo/issues/1616))
- phlo: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-airbyte: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-airbyte: connect to an Airbyte you run instead of bundling one ([#1607](https://github.com/phlohouse/phlo/issues/1607))
- phlo-airbyte: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-airflow: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-airflow: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-airflow: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-airflow: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo-airflow: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-airflow: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-alerting: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-api: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-api: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-api: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-api: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-api: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-api: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-api: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-api: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-api: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo-api: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-api: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-api: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-api: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-api: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-azure: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-azure: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-bigquery: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-catalog-plugin: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-catalog-plugin: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-clickhouse: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-clickhouse: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo-clickhouse: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-clickstack: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-core-plugins: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-dagster: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-dagster: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-dagster: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-dagster: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-dagster: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-dagster: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-dagster: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-dagster: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-dagster: launch a WAP run for an asset selection ([#1591](https://github.com/phlohouse/phlo/issues/1591))
- phlo-dagster: keep cron and watch running with WAP enabled ([#1592](https://github.com/phlohouse/phlo/issues/1592))
- phlo-dagster: let phlo materialize wait for a WAP run to be published ([#1593](https://github.com/phlohouse/phlo/issues/1593))
- phlo-dagster: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo-dagster: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-dagster: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-dagster: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo-dagster: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-dagster: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-dagster: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-databricks: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-dbt: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-dbt: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-dbt: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-dbt: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-dbt: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-dbt: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-dbt: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-delta: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-delta: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-dlt: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-dlt: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-duckdb: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-duckdb: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-duckdb: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-duckdb: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo-duckdb: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-duckdb: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-duckdb: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-duckdb: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-duckdb: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-ducklake: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-ducklake: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-ducklake: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo-ducklake: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-ducklake: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-ducklake: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-ducklake: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-fivetran: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-fivetran: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-gcs: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-gcs: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-hasura: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-iceberg: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-iceberg: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-iceberg: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-iceberg: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-lineage: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-lineage: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-lineage: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-mcp: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-minio: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-minio: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-minio: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-monitor: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-monitor: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo-monitor: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-nessie: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-nessie: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-nessie: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-nessie: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-nessie: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-nessie: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-nessie: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-nessie: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-nessie: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-nessie: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-nessie: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-observatory: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-observatory: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-observatory: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-observatory: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-openmetadata: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-otel: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-pandera: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-pandera: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-pandera: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-pandera: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-polaris: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-polaris: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-postgres: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-postgres: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-postgrest: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-rustfs: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-rustfs: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-s3: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-s3: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-sling: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-sling: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-sling: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-sling: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-sling: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-sling: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-snowflake: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo-snowflake: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-testing: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-testing: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-testing: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-transform: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-transform: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo-transform: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-transform: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-trino: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-trino: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-trino: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-trino: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-trino: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-trino: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-trino: let people sign in to Trino through the identity provider ([#1575](https://github.com/phlohouse/phlo/issues/1575))

### Changed
- phlo: parse unchanged environment and dotenv inputs once ([#1495](https://github.com/phlohouse/phlo/issues/1495))
- phlo: probe starting services every second ([#1496](https://github.com/phlohouse/phlo/issues/1496))
- phlo: load only hook plugins when the first event is routed ([#1498](https://github.com/phlohouse/phlo/issues/1498))
- phlo: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo: drop events below the level before processing them ([#1502](https://github.com/phlohouse/phlo/issues/1502))
- phlo: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo: fork step workers from a warm server and run one-step runs in-process ([#1512](https://github.com/phlohouse/phlo/issues/1512))
- phlo: reuse one event-log database connection per process ([#1513](https://github.com/phlohouse/phlo/issues/1513))
- phlo: install dev-mode extra packages in one uv call ([#1514](https://github.com/phlohouse/phlo/issues/1514))
- phlo: fix the start hook's dbt profile and drop its wait, empty deps and restart ([#1516](https://github.com/phlohouse/phlo/issues/1516))
- phlo: discover native schemas once per refresh, skipping dbt output ([#1517](https://github.com/phlohouse/phlo/issues/1517))
- phlo: keep Dagster out of the host CLI ([#1518](https://github.com/phlohouse/phlo/issues/1518))
- phlo: pause garbage collection while a materialize loads definitions ([#1519](https://github.com/phlohouse/phlo/issues/1519))
- phlo: check for the asset event tags table once per process ([#1520](https://github.com/phlohouse/phlo/issues/1520))
- phlo: pause garbage collection in step workers until definitions load ([#1521](https://github.com/phlohouse/phlo/issues/1521))
- phlo: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))
- phlo: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo: stage partitioned SQL batches as Arrow tables ([#1530](https://github.com/phlohouse/phlo/issues/1530))
- phlo-api: probe starting services every second ([#1496](https://github.com/phlohouse/phlo/issues/1496))
- phlo-api: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo-api: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo-catalog-plugin: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo-dagster: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo-dagster: fork step workers from a warm server and run one-step runs in-process ([#1512](https://github.com/phlohouse/phlo/issues/1512))
- phlo-dagster: reuse one event-log database connection per process ([#1513](https://github.com/phlohouse/phlo/issues/1513))
- phlo-dagster: install dev-mode extra packages in one uv call ([#1514](https://github.com/phlohouse/phlo/issues/1514))
- phlo-dagster: keep Dagster out of the host CLI ([#1518](https://github.com/phlohouse/phlo/issues/1518))
- phlo-dagster: pause garbage collection while a materialize loads definitions ([#1519](https://github.com/phlohouse/phlo/issues/1519))
- phlo-dagster: check for the asset event tags table once per process ([#1520](https://github.com/phlohouse/phlo/issues/1520))
- phlo-dagster: pause garbage collection in step workers until definitions load ([#1521](https://github.com/phlohouse/phlo/issues/1521))
- phlo-dagster: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))
- phlo-dagster: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dbt: fix the start hook's dbt profile and drop its wait, empty deps and restart ([#1516](https://github.com/phlohouse/phlo/issues/1516))
- phlo-dbt: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dlt: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dlt: stage partitioned SQL batches as Arrow tables ([#1530](https://github.com/phlohouse/phlo/issues/1530))
- phlo-iceberg: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-pandera: discover native schemas once per refresh, skipping dbt output ([#1517](https://github.com/phlohouse/phlo/issues/1517))
- phlo-trino: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))

### Fixed
- phlo: remove the --iceberg-schema option due in 0.21.0 ([#1499](https://github.com/phlohouse/phlo/issues/1499))
- phlo: wait for just-published state instead of failing the release ([#1504](https://github.com/phlohouse/phlo/issues/1504))
- phlo: upgrade acceptance from a release that already binds its environments ([#1506](https://github.com/phlohouse/phlo/issues/1506))
- phlo: give a slow Observatory home page the time left before the start deadline ([#1515](https://github.com/phlohouse/phlo/issues/1515))
- phlo: start every default service when the Observatory is enabled ([#1523](https://github.com/phlohouse/phlo/issues/1523))
- phlo: deliver a step worker's queued run-journal events before it exits ([#1525](https://github.com/phlohouse/phlo/issues/1525))
- phlo: keep pyarrow converting aware datetimes to UTC after pandera loads ([#1531](https://github.com/phlohouse/phlo/issues/1531))
- phlo: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo: ship Trino's tls files in the phlo-trino wheel ([#1543](https://github.com/phlohouse/phlo/issues/1543))
- phlo: keep project-added targets when regenerating the dbt profile ([#1545](https://github.com/phlohouse/phlo/issues/1545))
- phlo: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo: link the published docs from security hints and errors ([#1544](https://github.com/phlohouse/phlo/issues/1544))
- phlo: warn and keep a copy before regeneration replaces hand edits ([#1547](https://github.com/phlohouse/phlo/issues/1547))
- phlo: apply access_policies when publishing marts out of the lakehouse ([#1554](https://github.com/phlohouse/phlo/issues/1554))
- phlo: keep metrics made in Superset when publishing the semantic layer ([#1553](https://github.com/phlohouse/phlo/issues/1553))
- phlo: ship Airbyte's sibling service definitions in the phlo-airbyte wheel ([#1552](https://github.com/phlohouse/phlo/issues/1552))
- phlo: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo: keep the comments in phlo.yaml when commands change it ([#1556](https://github.com/phlohouse/phlo/issues/1556))
- phlo: let file exports read protected tables with access_policies applied ([#1557](https://github.com/phlohouse/phlo/issues/1557))
- phlo: keep Trino's catalog directory owned by the host user ([#1560](https://github.com/phlohouse/phlo/issues/1560))
- phlo: stop telling TLS projects their Trino files are stale ([#1559](https://github.com/phlohouse/phlo/issues/1559))
- phlo: keep the user's edits to policies.yaml when granting dev rights ([#1561](https://github.com/phlohouse/phlo/issues/1561))
- phlo: keep comments in dbt profiles.yml when phlo writes its target ([#1562](https://github.com/phlohouse/phlo/issues/1562))
- phlo: block only on advisories with a fixed release for the locked version ([#1564](https://github.com/phlohouse/phlo/issues/1564))
- phlo: leave out default services that need a disabled one ([#1565](https://github.com/phlohouse/phlo/issues/1565))
- phlo: keep the Windows case switch on cached environment reads ([#1567](https://github.com/phlohouse/phlo/issues/1567))
- phlo: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo: build image 0.17.6 with Go 1.26.12 and x/net v0.64.0 ([#1568](https://github.com/phlohouse/phlo/issues/1568))
- phlo: apply regenerated access rules without a restart ([#1572](https://github.com/phlohouse/phlo/issues/1572))
- phlo: say when a re-init keeps a Compose file that phlo.yaml changes ([#1576](https://github.com/phlohouse/phlo/issues/1576))
- phlo: launch WAP materialization from the host inside the stack ([#1574](https://github.com/phlohouse/phlo/issues/1574))
- phlo: migrate-image keeps the generated secret_env entrypoint ([#1577](https://github.com/phlohouse/phlo/issues/1577))
- phlo: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo: stop volume archives filling the engine's log and disk ([#1597](https://github.com/phlohouse/phlo/issues/1597))
- phlo: let an allow-list hold a user at no access ([#1598](https://github.com/phlohouse/phlo/issues/1598))
- phlo: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo: add load columns to an explicit table_schema and accept empty partitions ([#1604](https://github.com/phlohouse/phlo/issues/1604))
- phlo: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo: bump the minor version for breaking changes below 1.0 ([#1612](https://github.com/phlohouse/phlo/issues/1612))
- phlo: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))
- phlo: list [#1607](https://github.com/phlohouse/phlo/issues/1607) as a plain feature in the release notes ([#1615](https://github.com/phlohouse/phlo/issues/1615))
- phlo: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo: accept the OpenCode client id as a variable or secret ([#1621](https://github.com/phlohouse/phlo/issues/1621))
- phlo: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo: failing --json results keep the real outcome for remove, test and authz verify ([#1637](https://github.com/phlohouse/phlo/issues/1637))
- phlo-airbyte: ship Airbyte's sibling service definitions in the phlo-airbyte wheel ([#1552](https://github.com/phlohouse/phlo/issues/1552))
- phlo-airbyte: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-airbyte: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-airflow: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-airflow: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-airflow: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-airflow: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-airflow: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo-airflow: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo-airflow: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo-airflow: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-airflow: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-airflow: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-api: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-api: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-api: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-api: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-api: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-api: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-catalog-plugin: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-dagster: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo-dagster: launch WAP materialization from the host inside the stack ([#1574](https://github.com/phlohouse/phlo/issues/1574))
- phlo-dagster: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo-dagster: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dagster: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dagster: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-dagster: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-dagster: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo-dagster: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo-dagster: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo-dagster: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-dagster: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))
- phlo-dagster: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-dagster: accept the OpenCode client id as a variable or secret ([#1621](https://github.com/phlohouse/phlo/issues/1621))
- phlo-dagster: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-dagster: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-dbt: remove the --iceberg-schema option due in 0.21.0 ([#1499](https://github.com/phlohouse/phlo/issues/1499))
- phlo-dbt: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-dbt: keep project-added targets when regenerating the dbt profile ([#1545](https://github.com/phlohouse/phlo/issues/1545))
- phlo-dbt: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo-dbt: keep the comments in phlo.yaml when commands change it ([#1556](https://github.com/phlohouse/phlo/issues/1556))
- phlo-dbt: keep comments in dbt profiles.yml when phlo writes its target ([#1562](https://github.com/phlohouse/phlo/issues/1562))
- phlo-dbt: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dbt: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dbt: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-delta: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-dlt: link the published docs from security hints and errors ([#1544](https://github.com/phlohouse/phlo/issues/1544))
- phlo-dlt: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dlt: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dlt: add load columns to an explicit table_schema and accept empty partitions ([#1604](https://github.com/phlohouse/phlo/issues/1604))
- phlo-dlt: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-dlt: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-duckdb: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-ducklake: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-files: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-grafana: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-hasura: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-iceberg: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-iceberg: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-mcp: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-minio: keep the Windows case switch on cached environment reads ([#1567](https://github.com/phlohouse/phlo/issues/1567))
- phlo-minio: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-minio: build image 0.17.6 with Go 1.26.12 and x/net v0.64.0 ([#1568](https://github.com/phlohouse/phlo/issues/1568))
- phlo-minio: migrate-image keeps the generated secret_env entrypoint ([#1577](https://github.com/phlohouse/phlo/issues/1577))
- phlo-minio: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-nessie: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-nessie: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-nessie: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-nessie: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-nessie: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-nessie: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-observatory: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-observatory: block only on advisories with a fixed release for the locked version ([#1564](https://github.com/phlohouse/phlo/issues/1564))
- phlo-observatory: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-observatory: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-observe-plugin: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-openmetadata: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-pandera: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-pandera: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-pandera: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-pgweb: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-polaris: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-polaris: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-polaris: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-postgres: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-postgres: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-postgrest: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-sling: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-superset: keep metrics made in Superset when publishing the semantic layer ([#1553](https://github.com/phlohouse/phlo/issues/1553))
- phlo-testing: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-testing: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-transform: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-transform: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-transform: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-trino: ship Trino's tls files in the phlo-trino wheel ([#1543](https://github.com/phlohouse/phlo/issues/1543))
- phlo-trino: warn and keep a copy before regeneration replaces hand edits ([#1547](https://github.com/phlohouse/phlo/issues/1547))
- phlo-trino: apply access_policies when publishing marts out of the lakehouse ([#1554](https://github.com/phlohouse/phlo/issues/1554))
- phlo-trino: keep Trino's catalog directory owned by the host user ([#1560](https://github.com/phlohouse/phlo/issues/1560))
- phlo-trino: apply regenerated access rules without a restart ([#1572](https://github.com/phlohouse/phlo/issues/1572))
- phlo-trino: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo-trino: let an allow-list hold a user at no access ([#1598](https://github.com/phlohouse/phlo/issues/1598))
- phlo-trino: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-trino: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-trino: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))

### Contributors
Thanks to our contributors for this release:
- @iamgp (420 commits)

---
Full Changelog: https://github.com/phlohouse/phlo/compare/v0.20.0...v0.21.0

### Release notes

#### Added
- phlo: `access_policies` entries with `tables` limit a user to allow-listed tables (`schema.table` or `schema.*`); every other table, including ones created later, is closed to that user (#1535)
- phlo-trino: enforces table allow-lists on the main server, keeping masks and row filters on the allowed tables
- phlo-observatory: the Access tab lists the allow-listed users who can and cannot read a table
- repo: agent review, issue triage, `@phlo-agent` requests and weekly
  maintenance run in GitHub Actions with opencode (`agent-review.yml`,
  `agent-maintenance.yml`); skills in `.agents/skills/`, GitHub writes in
  `scripts/agent_github.py`
- phlo-airflow: run a project's assets, checks and schedules on Apache Airflow 3.4 instead of Dagster (preview). Each asset becomes a DAG with its checks, cron schedule, retries, partitions and lineage; `watch=`, freshness alerts and retention get their own DAGs.
- phlo: `phlo init --orchestrator airflow` starts a project on Airflow (the stack's extra without Dagster, plus `airflow`).
- phlo: `phlo materialize` and `phlo status` come from the active orchestrator; on Airflow they start and await the selected DAG runs and print a failed run's cause.
- phlo-airflow: `cron` and `watch` keep running with WAP enabled. Each cron becomes a `phlo_wap_cron_<hash>` DAG and each watch DAG starts a WAP batch: the DAG prepares the launch, runs the assets' DAGs in order and records the runs, so each trigger publishes as one commit with `schedule:<name>` or `sensor:<name>` as its author. A repeated trigger never launches twice.
- phlo-airflow: `phlo materialize --wait` waits until a WAP batch is published and reports the commit hash, or exits non-zero with the reason.
- phlo-airflow: Write-Audit-Publish and `approve=` on Airflow. `phlo materialize` stages the selection on one staging ref, tasks verify the sealed launch before writing, and the `phlo_platform_wap` DAG publishes a batch once every run succeeded and its blocking checks passed (holding `approve=` assets for `phlo wap approve`); `phlo_platform_wap_cleanup` removes old staging refs.
- phlo-azure: Azure Storage (Data Lake Storage Gen2 or Blob Storage) as the project's object store (new package, `phlo[azure]`); `phlo init --object-store abfss://container@account.dfs.core.windows.net/prefix`
- phlo: `abfss://` object store locations; Trino and Nessie read an Azure container with the account's shared key
- phlo: `phlo backup create` checks free space at the target before stopping anything and refuses when the lakehouse does not fit (`--skip-space-check` starts anyway), and removes helper containers and unfinished sets an interrupted backup left behind.
- phlo: `-h` works everywhere `--help` does, and `phlo help [COMMAND...]` prints the same help
- phlo: root help groups commands by job and never cuts a summary short with `...`
- phlo: every command takes `--json`, before or after the command. A command with a structured result prints it; any other returns what it printed as `data.output`, child processes included. Commands that stream or are interactive (`dev`, `monitor`, `mcp serve`) refuse it with `json_not_supported` before running
- phlo: with `--json`, nothing is written to stderr on success (what a command wrote there becomes `warnings`), and a failure is one error line on stderr with an empty stdout
- phlo: `--json` results for `alerts test|list|status`, `tables inspect`, `branch create|delete`, `lineage inspect|impact|status` and `duckdb tables`
- phlo: `--json` now gives its own structured result on about 90 more commands (secrets, services, config, env, test, authz, compliance, contracts, migrate, schema, lineage, branch merge, catalog, transform, dbt, hasura, fivetran, sling, openmetadata, postgrest, clickhouse, clickstack, duckdb), where it used to return the printed text as `data.output`
- phlo: a command that prints a tool's output and then a result (`services start`, `dbt run`) is read as that result, with the tool's output reported as `warnings`
- phlo: `object_store:` block in `phlo.yaml` keeps tables in a bucket outside the stack and replaces MinIO everywhere; `phlo init --object-store URL --region R`; `phlo doctor` checks the bucket
- phlo-s3: Amazon S3 and S3-compatible services as the project's object store (new package, `phlo[s3]`)
- phlo connect: engine recipes (DuckDB, PyIceberg, Spark, Databricks, Snowflake) for tables in a Google Cloud Storage bucket or an Azure storage container; phlo-gcs and phlo-azure register their stores as connect endpoints
- phlo-dbt: `phlo dbt adopt` moves an existing dbt project (Snowflake, BigQuery, Databricks, Postgres) into the lakehouse: copies it without credentials or build output, re-points sources and model configs at the lakehouse, ports its SQL to the lakehouse engine and lists what needs a hand rewrite
- phlo-dbt: `phlo dbt portability` checks a dbt project's SQL (or compiled SQL) against the lakehouse engine or any `--to` engines
- phlo: engine-neutral SQL portability check and safe rewrites (`phlo.sql_portability`); query engines may list their function names (`sql_function_names`), and DuckDB does
- phlo: `@phlo.export(deliver_to=[...])` delivers each published set to named destinations in `phlo.yaml` (`exports.destinations`), with credentials from project secrets, chosen by URL through a new `export_destination` capability family (ADR 0119)
- phlo: `phlo exports destinations`, `phlo exports test` and `phlo exports deliver` check, probe and resend deliveries
- phlo-core-plugins: `file://`, S3-compatible `s3://` and `sftp://` export destinations (host key checked, files renamed into place, manifest last)
- phlo-postgres: `postgresql://` export destination that loads CSV and Parquet outputs into tables in one transaction
- phlo-clickhouse: `clickhouse://` export destination that loads CSV and Parquet outputs and swaps tables atomically
- phlo-dbt, phlo-ducklake: a successful dbt build on a DuckLake now expires the half-built snapshots it committed between the lake's state before the build and its state after it (one per statement, so about one per model), and deletes the files only they referenced. Snapshots another writer committed during the build, any snapshot with a commit message, and the build's final state are kept; when two builds overlap, or a build fails, nothing is expired (builds are recorded in a `phlo_build_runs` table in the catalogue database). Failing to take the marker never fails the build. The store declares the new `BuildSnapshotStore` capability, so dbt names no store; `DBT_KEEP_BUILD_SNAPSHOTS=true` keeps every snapshot.
- phlo-ducklake: every table write (create, append, merge, overwrite, delete, rollback, import, retention delete) is committed with the asset, logical partition and run it belongs to (DuckLake `commit_extra_info`, author `phlo`), from the new `phlo.capabilities.write_scope` that the Dagster and Airflow adapters set for each asset run and run group. `list_snapshots` reports them, and the lake's `main.snapshot_for_date(d[, table_name])` macro returns the newest snapshot written for a partition on or before `d`, so time travel (`AT (VERSION => ...)`) follows the logical date of backfilled data.
- phlo-dlt, phlo-sling, phlo-ducklake: `change_tracking` ingestion argument. A merge compares a content hash (`_phlo_row_hash`, every source column except the key, load metadata and `hash_exclude`) and writes only new or changed rows; a run with no changes commits nothing. `soft_delete` marks keys a full refetch no longer returns with `_phlo_deleted_at` (optionally scoped by parent columns), and `current_view` keeps a `<namespace>_current.<table>` view of live rows. Runs report `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`. Table stores declare it through `TableStoreSupport.merge_policies` and `ChangeMergeTableStore`; DuckLake supports all of it, and other stores refuse it before the source is read.
- phlo-ducklake: `DUCKLAKE_METADATA_SCHEMA` keeps DuckLake's own `ducklake_*` tables in their own schema of a Postgres (or DuckDB) catalogue, so a hosted Postgres such as Supabase does not serve them over its REST API. The ATTACH Phlo runs, the dbt profile it generates and the `phlo connect` DuckDB recipe all pass it, and table history, partition and snapshot reads find the tables there.
- phlo-ducklake: keep the lake's Parquet data in an S3-compatible bucket (AWS S3, Cloudflare R2, MinIO, RustFS, Tigris). `DUCKLAKE_DATA_PATH=s3://...` with `DUCKLAKE_S3_*` settings or the project's `S3_*` secrets; every DuckDB connection (writes, maintenance, the DuckDB engine, `setup_statements`) registers them as a temporary secret scoped to the data path. A project with an S3 `object_store` block keeps the lake's data there by default. A bucket path without credentials is refused; the AWS credential chain is opt-in (`DUCKLAKE_S3_CREDENTIAL_CHAIN`). `phlo connect` recipes create the same secret (#1614)
- phlo-gcs: Google Cloud Storage as the project's object store (new package, `phlo[gcs]`); `phlo init --object-store gs://bucket/prefix`
- phlo: optional `{{role.key?}}` placeholders in service manifests, `ObjectStoreClients` and `ListableObjectStore` provider protocols, and fsspec filesystems on DuckDB engine attachments, so stores that do not speak S3 plug in without changes to Nessie, Trino, Iceberg, Delta or DuckDB
- ci: a nightly lived-in project lane (`scripts/lived_in_project.py`) installs
  phlo and every package from wheels, runs a hardened (`--secure`) stack as the
  host user, edits phlo.yaml, the dbt profile, the access policies and a
  generated file by hand, then re-runs `services init`, `add`, `remove`,
  `init --force` and `upgrade plan`. It fails if anything the user wrote is
  lost, any project path changes owner, a generated secret leaks into
  container configuration or logs, or the hardening is not really on
- phlo-dagster: runs published through Write-Audit-Publish land on a Nessie commit that records who triggered them (`commitMeta.authors`: the signed-in user, the host user of `phlo materialize`, the schedule or sensor) and what ran (`commitMeta.properties`: run ID, job, asset selection, phlo and code version, approver). The target still moves by strict fast-forward, onto a merge commit whose content is exactly the audited source (#1571)
- phlo-nessie: `NessieResource.merge_branch(commit_meta=...)` records authors and properties; `published_source_hash` maps a publication commit back to its source
- phlo-api: signed branch merges record the person who merged, their signature, reviewer and incident on the merge commit
- phlo: an `orchestrator_read_model` capability lets the Observatory read and drive any orchestrator; phlo-airflow implements it over Airflow's REST API, so assets, jobs, runs, schedules, partitions, check history, run logs, launch, backfill, retry, cancel and schedule on/off work on Airflow projects
- phlo-api: an `airflow` extra, selected automatically when the stack runs Airflow
- phlo: add `phlo connect` and the Observatory Connect page: values, steps and snippets for Power BI, Tableau, Looker, Metabase, DBeaver, JDBC, Python, DuckDB, PyIceberg, Spark, Databricks and Snowflake, from `connect_endpoint` and `connect_client` capabilities
- phlo-trino: add an opt-in read-only `phlo-reader` query identity (`phlo connect --reader on`)
- phlo-nessie: add an opt-in read-only Iceberg REST catalogue for engines outside the stack (`phlo connect --catalog on`)
- phlo-s3: offer the project's bucket to engines outside the stack; Snowflake reaches an AWS bucket through an IAM role
- phlo: add `phlo monitor`, a live terminal view of the lakehouse: services with CPU, memory, network and disk, assets and their freshness, pipelines with their runs and schedules, and the run journal, with events as they happen. Restart a service, materialize an asset, launch a pipeline, pause or resume its schedule, and cancel or retry a run, each after a confirmation that says what will happen. The screen ships for Linux, macOS and Windows in the new phlo-monitor package.
- phlo-transform runs emit `transform.start`/`transform.end` (with built relations) and `lineage.edges` events, like dbt, and contribute `phlo-transform.transform` run evidence
- Packages can name state they keep inside the project with a `phlo.project_state` entry point; `phlo services init` records it as the `phlo.backup.state` label and `phlo backup` keeps it
- The Observatory workflow wizard offers a Phlo Transform model as a transform stage; wizard contributions can supply their own `scaffold`
- phlo-transform: full refresh of any transform asset (the `phlo/full_refresh_asset` run tag, `phlo transform run --full-refresh`) rebuilds the model from scratch instead of being refused
- phlo-transform: `@incremental partition=<column>` models with one date column are daily-partitioned assets whose runs rebuild only that day (`--partition-key`)
- phlo-transform: models build into ClickHouse when it is the project's query engine; ClickHouse now describes its session (`SessionQueryEngine`)
- phlo: `EngineSession.options` carries a dialect's other connection settings by name, so a tool opens any engine without knowing it
- phlo: `query_auth.users` in `phlo.yaml` adds query users that are not services (people, BI tools, downstream consumers), each with `read` or `write` access and its own generated password secret (`QUERY_USER_<USER>_PASSWORD` unless named). They sign in like service identities, the engine declares their passwords so `phlo services init` and `phlo services start` generate them, and `phlo secrets rotate` rotates them (#1534).
- repo: add a dev container (`.devcontainer/`) with Python, uv, Node.js and
  Docker; local check evidence now goes in the ignored `.artifacts/` folder
- phlo: `phlo services init --secure` turns on the hardened set in one go: internal TLS, query sign-in, and the `phlo.yaml` settings each installed service declares in a new `hardening:` block (MinIO encryption at rest, the Trino query audit log). Settings the project already has are kept. Off by default (#1536).
- phlo-snowflake: new preview package that makes a Snowflake account the project's query engine through the Snowflake SQL API, with a programmatic access token or key-pair authentication; phlo-transform builds models in it (`phlo[snowflake]`)
- Opt-in sign-in to Trino through the stack's identity provider:
  `query_auth.identity_provider` in phlo.yaml lets people use the Trino web UI
  and CLI with OAuth 2.0 and lets tools send the provider's tokens (JWT).
  Access is granted to the people listed under `identity_provider.people`;
  service identities and `query_auth.users` keep their passwords. Off by
  default.
- phlo-dagster: with WAP enabled, `phlo materialize --select` and the new `phlo backfill --select` launch a whole asset selection (groups, tags, `+asset`, lists) as one Dagster run on one `pipeline-run-*` branch, published as one commit. The selection is resolved against the launching Dagster endpoint before the branch is created and sealed in the launch manifest; workers and promotion refuse a run whose assets differ.
- Nightly WAP matrix (`.github/workflows/wap-matrix.yml`, `scripts/benchmarks/wap_matrix.py`): every Write-Audit-Publish path (manual, mixed dlt/dbt/seed/export selections, incremental dbt, failing checks, retries, approval, overlapping runs, cron, watch, backfill) on a fresh lakehouse, on Dagster, Airflow and Dagster with TLS.
- phlo-dagster: `phlo materialize --wait [--timeout SECONDS]` under WAP returns only once the run is published, blocked or failed, exits zero only when it was published, and reports the publication commit hash (or the failure reason code, such as `asset_checks_failed` or `approval_required`) in its output and `--json`. `phlo backfill --timeout` bounds each partition's wait.
- `phlo wap discard RUN_ID` deletes an ended, unpublished WAP run's staging branch and query catalog on the promotion sensor's next tick, instead of waiting for retention.
- phlo-dagster: `cron` and `watch` keep running with WAP enabled. Each cron (per partitioning) becomes a `phlo_wap_cron_<hash>` schedule and each watch sensor launches through WAP: the trigger prepares and submits the WAP launch itself, runs the assets as one WAP run and records `schedule:<name>` or `sensor:<name>` as the publication's author. A retried tick or repeated change never launches twice.
- phlo: `connections:` in `phlo.yaml` names warehouses and other outside databases once, with credentials from project secrets; `phlo connections list` checks them and `phlo connections test` connects (ADR 0134)
- phlo-snowflake: Snowflake as a `connections:` type, signed in with a programmatic access token, a key pair or a password
- phlo-bigquery: new package; BigQuery as a `connections:` type, signed in with a service account key or, when asked, the environment's Google credentials
- phlo-databricks: new package; a Databricks SQL warehouse as a `connections:` type, signed in with a personal access token or a service principal
- phlo-sling: `source_conn`, `target_conn` and `phlo sling run` take a `connections:` name; `connection://<name>/<schema>` export destinations load outputs into warehouse tables
- phlo-testing: warehouse emulators (fakesnow, goccy's BigQuery emulator, a DuckDB-backed Databricks SQL warehouse) served under the vendors' host names, and a shared live round trip

#### Changed
- phlo-duckdb: refuses table allow-lists, since DuckDB has no users to limit
- phlo-airbyte: phlo no longer runs Airbyte. Airbyte runs only on Kubernetes, so
  the Airbyte containers `phlo services add airbyte` added never ran a sync (ADR
  0129). Connections now sync in an Airbyte you run with `abctl` (or Helm) or in
  Airbyte Cloud, through Airbyte's public API: set `AIRBYTE_API_URL` and the
  `AIRBYTE_CLIENT_ID` / `AIRBYTE_CLIENT_SECRET` project secrets (see
  docs/guides/sync-airbyte-connections.md). Projects that enabled the old
  services: `phlo services stop`, then `phlo services remove airbyte`.
- phlo: a service.yaml can name the `orchestrator` it belongs to; such a service is a default only while that orchestrator is active, so installing a second orchestrator's package adds none of its services to the stack.
- phlo: a service declares `host_identity` in its service.yaml to run as the host user; core no longer names Dagster's services for that, for restarts after `phlo services add`, or for the dbt compile hook.
- phlo: run rules shared by orchestrators (isolated-write checks, approval refusal, retry classification, run groups, partition keys, workflow loading) moved from phlo-dagster into `phlo.orchestrators`.
- phlo-api: FastAPI 0.142 or later (Airflow 3.4 needs it); the route table reads lazily included routers.
- phlo: WAP launch, verification, promotion and cleanup moved from phlo-dagster to `phlo.orchestrators.wap`; orchestrators supply a `WapRunStore`.
- phlo: the WAP evidence profile requires the terminal evidence of the orchestrator that ran the batch (`dagster.terminal` or `airflow.terminal`), not always Dagster's.
- phlo: commands that delete something you can't get back now say what goes and ask first, and take `--yes` to skip the question: `phlo secrets unset`, `phlo secrets recipients remove`, `phlo branch delete`, `phlo services remove` and `phlo wap discard`. Without a terminal, in CI or with `--json` they exit 2 unless `--yes` is passed
- phlo: `phlo branch delete --force` is replaced by `--yes`; `--force` never changed anything
- phlo: `phlo services remove` names the dependent services it also removes before it removes them
- phlo: errors that point to a fix now end with a `Run:` line, and `--json` callers get the same command in `next_steps`
- phlo: `phlo backfill` reports a missing asset or date range, a bad date or `--parallel 0` as a usage error (exit 2), and no longer prints "Error: Error:"
- phlo: `--no-color` and `--non-interactive` work after any command (`phlo services list --no-color`), not only right after `phlo`. Root help lists them under Global Options; every other help page points there
- phlo: `--no-color` (and the `NO_COLOR` environment variable) now turn off colour in phlo's own output too, not only in Rich tables
- phlo: `phlo services stop --volumes` now shows what it deletes and asks first; scripts pass `--yes`. With `--service` it is refused, because Compose only deletes volumes for the whole project (use `phlo services reset --service`); with `--profile` it says that the default services and all of the project's volumes go too
- phlo: a run without a terminal, with `--non-interactive` or `--json`, or in CI (`CI` set) never prompts; a missing value or confirmation fails with exit code 2 and names the option to pass (`secrets set`, `secrets rotate` with or without `--json`, `authz identity assign`, `services reset`, `migrate schema apply`, `workflow create`)
- phlo: cancelling (Ctrl+C, or No at a confirmation, including `services reset` and `migrate schema apply`) prints `Cancelled.` and exits 130 instead of `Aborted!` and 1
- phlo: a command group run without a subcommand, including with only options such as `phlo --json services`, shows its help and exits 0, like `phlo services` always did
- phlo: with `--json`, a failed command now writes nothing to stdout and its error document as one line on stderr, so stdout only ever holds a successful answer. Results that carry data alongside a failure (doctor, preflight, bulk checks) stay on stdout
- phlo: `--format json` is gone from `branch list|diff`, `tables list|history`, `schema list|diff`, `migrate run|status`, `migrate schema diff|plan|history`, `sling discover`, `duckdb query`, `config inspect` and `operations maintenance`; use `--json`. `operations maintenance apply --plan` accepts the saved result of `plan --json`
- phlo: CLI commands now use one name per concept, with no aliases for the old names: `phlo catalog tables|describe|history` is `phlo tables list|inspect|history`, and `phlo catalogue` (the phlo-catalog data catalogue) is `phlo catalog`
- phlo: `phlo schema-migrate` is `phlo migrate schema`, beside the other migrations
- phlo: commands that show one item's details use `inspect`: `phlo config inspect`, `phlo dataset inspect`, `phlo schema inspect`, `phlo lineage inspect` and `phlo plugin inspect` (were `show` or `info`)
- phlo: `phlo wap pending` is `phlo wap list`, and `phlo sling conns` is `phlo sling connections`
- phlo: `phlo validate-schema` is now `phlo schema validate`, which loads the schema and checks its fields; turn checks off with `--no-check-constraints` or `--no-check-descriptions` (those flags did nothing before)
- phlo: `phlo validate-workflow` is gone; `phlo workflow check` checks the same things and now also accepts a folder
- phlo-nessie, phlo-trino, phlo-dagster, phlo-polaris, phlo-airbyte, phlo-iceberg, phlo-delta: object store location, region and addressing come from the `object_store` role instead of MinIO's fixed `s3://lake`, `us-east-1` and path-style values
- phlo, phlo-pandera: the contract refresh before each `phlo materialize` discovers the project's native quality schemas once per refresh, not once per table, and the discovery no longer walks a dbt project's `target`, `logs` and `dbt_packages` folders. In a medium lakehouse a 50-model dbt group run went from 21.6 to 19.5 seconds.
- phlo-dagster: the generated `dagster.yaml` uses `phlo_dagster.pooled_storage.PooledPostgresStorage`, Dagster's Postgres storage with the same configuration whose event log keeps one connection per process instead of opening a new connection for every event a run writes. A 50-model dbt run writes about 150 events; in a medium lakehouse the dbt group fell from 22 s to 19 s and 25 small ingestion assets from 48 s to 45 s. Run and schedule storage still connect per query, so many concurrent runs stay within Postgres's connection limit
- `phlo services start` starts Dagster's code server and webserver while Nessie and Trino start, instead of after both are healthy. Loading definitions and serving the UI touch neither; the Dagster daemon, which runs schedules, sensors and queued runs, still waits for them, and `phlo services start` still waits for every service before it reports success. In a medium lakehouse (25 dlt assets, 50 dbt models) the Dagster UI was healthy at 36 s instead of 47 s, and the whole start finished in about 71 s instead of 78 s.
- phlo-dagster: on Linux, a run's step worker processes now fork from a server that has already imported Dagster, dlt, pyiceberg, pandas and pyarrow, instead of starting a new Python each time, and a run with a single step (one asset, or one dbt group of many models) runs it in the run's own process. In a medium lakehouse (25 small ingestion assets, 50 dbt models) materializing the 25 assets fell from 72 s to 44 s and the dbt group from 27 s to 19 s. A `start_method` in a run's executor config and `PHLO_FORCE_MULTIPROCESS_EXECUTOR` keep Dagster's own behaviour
- phlo-dbt: the start hook no longer waits 5 seconds first, runs `dbt deps` only when the project declares packages, and no longer restarts the Dagster webserver and daemon (Dagster's code server holds the definitions, so the restart only delayed start).
- phlo-dagster: in dev mode the Dagster containers install their local extra packages (`PHLO_DEV_EXTRA_PACKAGES`) in one `uv pip install` instead of one per package, falling back to one at a time if the batch fails. With the default 14 packages this cuts each container's install from about 17 s to 5 s; `phlo services start` on a dev stack fell from 121 s to 109 s
- phlo-dagster: dev mode no longer rebuilds a local package that is already installed editable from the same folder and whose `pyproject.toml` has not changed (uv rebuilds every requested editable package, about a second each). A declared local package installed by that step is not installed a second time.
- Dagster's event log no longer opens a second database connection for every materialization to check that its asset event tags table exists. The pooled event log storage remembers a table once it has found it, and forgets them all when the schema is upgraded. Storing the events of a 50-model dbt group went from 2.1 s to 1.35 s.
- phlo-api: the Observatory action-availability page looks up the installed upload source once per request instead of once per CSV action (each lookup rediscovered every capability provider), about 2x faster on its own
- phlo-catalog-plugin: the catalogue hook ignores events it never turns into catalogue events (log records among them) before it resolves its client, so API requests and runs stop building settings for every log line
- phlo: the first log event or hook event in a process now loads only hook plugins (`phlo.plugins.hooks`) instead of every installed plugin family, which cost about 1.8 s per process; CLI commands with `PHLO_LOG_EXPORT_LEVEL=INFO` drop from about 2.5 s to 0.5 s. Hook providers in other plugin families still receive events once their family is loaded
- phlo: every service with a healthcheck is probed every second while it starts (`start_interval`), so services that wait on it start as soon as it is ready instead of up to 30 s later; `phlo services start` on a default stack goes from about 70 s to about 53 s
- phlo: settings read the process environment and `.phlo` dotenv files once per change instead of on every construction, so API requests, definitions loads and CLI commands stop re-parsing unchanged inputs (Observatory API requests 2-4.5x faster); values still follow any environment or file change at once
- phlo: `phlo services init` chooses the Phlo API's provider extras from phlo-api's published extras and what the project selects, installs and runs, instead of lists in the CLI. `PHLO_API_EXTRAS` is now always written for stacks with the API (ADR 0122).
- phlo-api: development containers map extras to workspace packages from phlo-api's own optional dependencies instead of a hand-kept list.
- phlo-api: promoting a notebook cell uses the project's transformation provider (`TransformationProviderPlugin.get_model_promotion`). phlo-dbt provides dbt models; the API mounts the provider's folder through `PHLO_NOTEBOOK_MODELS_DIR` rather than always mounting a dbt folder, and Observatory names the provider. phlo-api gains a `dbt` extra.
- `phlo materialize`, `phlo backfill` and `phlo logs` no longer import Dagster on the host. The `phlo_dagster` package now loads its public names on first use, and the default partition key is worked out without building Dagster's partition definition. A `phlo materialize` spends about 0.7 s less before it reaches the container (2.1 s to 1.45 s on a 4 vCPU machine).
- phlo: packages extend service images through one generic contract. Images that accept additions declare `build.extension_point` (Dagster and the Phlo API offer `phlo-runtime`) and mark where contributed build stages and runtime steps go; packages register an `ImageBuildContribution` under the `phlo.image_builds` entry point, used only when the project needs it. An extended image is built locally; a contributor that fails stops `phlo services init` (ADR 0121).
- phlo-transform: the engine build stage, `PHLO_TRANSFORM_*` build arguments and approved-binary option now come from the phlo-transform package, so lakehouses that do not use it no longer get them in their Dagster and API Dockerfiles or Compose file. The approved prebuilt engine now also reaches the Dagster image.
- phlo-api: the API mounts one `.phlo/editors` directory for editors that packages add to Observatory, instead of a phlo-transform directory; phlo-transform keeps its drafts in `.phlo/editors/transform` (drafts in the old `.phlo/transform-editor` are not carried over).
- phlo-api: the image no longer keeps a list of package extras in its Dockerfile; after installing, the build log names any `PHLO_API_EXTRAS` entry the installed phlo-api does not publish (until now these were dropped silently).
- phlo: structured log events below the configured level are dropped before redaction, timestamps and context merging run on them; most debug and info events in a process never pass the level, so API requests and CLI commands stop paying for them
- phlo-airflow: Apache Airflow moved to the `phlo-airflow[runtime]` extra; `phlo[airflow]` still installs it
- phlo: orchestrator adapters declare the services that keep each run's `phlo/ref` tag (`run_ref_tag_services`), which turns Observatory actions on for Airflow stacks
- all packages: every phlo-* package is now licensed AGPL-3.0-or-later, like phlo itself, and ships a copy of the licence in its wheel. Earlier releases of the packages said MIT (phlo-catalog-plugin: Apache-2.0) because their metadata was never updated when phlo moved to the AGPL; those releases keep their licence. phlo-monitor and phlo-observatory also carry the MIT notices of the third-party code they bundle (`AGPL-3.0-or-later AND MIT`).
- phlo-monitor: `phlo monitor` opens on an overview of what matters now: runs in progress with what they are doing, what needs attention (failed runs with their error, stale assets, services that are down), every service's health on a line or two, recent runs and activity. Runs, Assets, Pipelines and Services are plain tables on tabs 2 to 5, in an order that stays put.
- phlo-monitor: the overview keeps the graphs: CPU, memory, network and disk totals with a dotted line of the last minutes, a strip of the day's runs, and thin bars of each service's share of CPU and memory. The Services tab charts the selected service's CPU and memory over time.
- phlo-monitor: the same keys work on every tab: `enter` opens (a run's steps with why it failed, a service's live output, an asset's or pipeline's details), `r` runs it again (materialize, launch, retry or restart), `c` cancels a running run, `p` pauses or resumes a schedule. Every key is lower case, and the key line shows only the keys that work on the selected row.
- phlo-monitor: service numbers are at most a second old. The feed keeps the runtime's `stats` running instead of asking for a two second reading every two seconds, and the screen shows readings as they arrive instead of counting and gliding to them.
- phlo-transform is part of blessed core next to dbt (dbt stays the `phlo init` default), covered by the release gates and the transform-stack golden path, which now also builds a daily-partitioned model and restores a backup (ADR 0126)
- The WAP run-evidence profile fills its transform stage from the project's transformation provider, and only the root contributions and their dependencies add requirements, so an installed but unused engine no longer demands evidence
- phlo-transform: the adapters and features phlo uses come from the installed engine's own report (`phlo-transform capabilities --json`), not a hard-coded list; an engine too old to report them is refused with reinstall guidance
- phlo-transform: the Dagster and API images copy the pinned engine from its published image (`ghcr.io/phlohouse/phlo-transform-engine`, by commit and digest) instead of compiling Rust, so a transform lakehouse's first start no longer spends 15 to 20 minutes building the engine; `PHLO_TRANSFORM_REF` still compiles another commit
- phlo-api, phlo-dagster: the images ship compiled bytecode for their Python packages. Both run as a non-root user (the host user on Linux) that cannot write `__pycache__` into site-packages, so every API worker and every Dagster run, step and sensor process used to compile every module it imported: importing the API went from about 8.9 s to 4.7 s and Dagster's core libraries from about 5.6 s to 2.3 s per process. The images are about 260 MB larger
- phlo: `phlo doctor --security` reports security options left off (Trino and Nessie sign-in, plain-HTTP Trino, internal TLS, Postgres TLS, MinIO encryption and audit logging, the Trino query audit log, web UI sign-in, HTTP authorization, plaintext secrets) as warnings when the project is regulated or `PHLO_ENVIRONMENT` is not a development one, not only when ports are exposed. A developer's loopback stack still reports them as info. Providers use the new `AdvisorContext.severity_for_gap()`.
- phlo-dlt: `partitioned_sql_resource` hands each fetched batch to DLT as an Arrow table typed the way DLT types rows, instead of one Python dict per row. DLT normalizes Arrow without a per-row pass: a 250k-row Postgres partition's extract fell from 8.4 s to 1.0 s and its whole run from 12 s to 4.8 s. Column hints (including text columns from the validation schema) are honoured; a batch Arrow cannot hold as DLT would (nested values, mixed types) goes to DLT as rows, and so does the rest of the partition. `run_partitioned_sql_batches` and `column_hints` are exported
- `phlo materialize` turns Python's cyclic garbage collector off while the run process loads Dagster and the project's definitions, then freezes what it loaded and turns the collector back on before the run executes. Loading allocates millions of long-lived objects, and the collector walked them about 700 times for nothing. In a medium lakehouse (25 dlt assets, 50 dbt models) a one-asset materialize went from 9.9 s to 8.7 s and the 50-model dbt group from 20.5 s to 17.0 s.
- phlo-dagster: a run's steps now run on threads instead of one worker process per step, so the definitions load once per process rather than once per step. On Linux, when many steps are ready at once they are split into batches over the run's process and up to one warm worker process per CPU. macOS hosts, which ran every step one at a time, now run them on threads of the run's process. On the scale envelope at 0.25 (fresh lakehouse, 4 vCPU), 25 small ingestion assets fell from 28.8 s to 13.1 s and the Python CPU the whole pipeline used from 70 s to about 31 s. `PHLO_FORCE_IN_PROCESS_EXECUTOR` and `PHLO_FORCE_MULTIPROCESS_EXECUTOR` keep the old behaviours
- phlo-dbt: generated dbt profiles use 8 threads instead of 2 (`DBT_QUERY_THREADS`); dbt's threads mostly wait on the query engine
- phlo-dlt: staged rows get their `_phlo_row_id` ULIDs from one vectorised call instead of a Python object per row (250k rows: 0.7 s to 0.08 s)
- phlo-iceberg: a merge skips its per-key delete when the table's file bounds show no file can hold an incoming key, as on a first load or a new day's keys (a 250k-row merge into a new partition: 6 s to 2.2 s)
- phlo: capability discovery is reused while the installed plugins, environment and project configuration are unchanged, so the steps of one run share one discovery
- phlo: the WAP report records `evidence_completeness`, `missing_evidence` and the composed `evidence_profile` after promotion; the release golden path requires a promoted run to be complete.
- phlo-dagster: the `dagster.terminal` contribution is proven by the terminal event, not a lineage stage.
- phlo: the WAP transform requirement follows the engine a run used (dbt or phlo-transform) rather than the project's selected transformation provider (ADR 0125 replaces ADR 0126's transform slot).
- phlo-dagster: a WAP launch can mix unpartitioned assets with assets that share one partitioning, as Dagster runs them without WAP. `phlo materialize --select`, `phlo backfill --select`, WAP cron schedules and watch sensors run seeds, daily marts and exports as one run published as one commit; the partitioned assets build the partition and the rest are rebuilt whole (in each partition's run for a backfill). Only two different partitionings in one selection are refused. Assets on one cron no longer split into a WAP schedule per partitioning.
- WAP runs whose target moved after launch are rebased onto the target and published when they changed different tables, instead of being held as `target_hash_drift`. Overlapping scheduled, watched and manual runs now all publish (ADR 0128). Nessie offers this as `rebase_branch`.
- WAP runs of the same assets no longer block each other: a schedule tick, watched change, `phlo materialize` or backfill partition whose assets an earlier run is still writing waits in a launch queue and launches once that run settles, and later ticks join the launch already waiting (Dagster's `phlo_wap_queued_launches` sensor; Airflow's `start_batch` waits).
- A fresh process no longer rebuilds capability providers on its second discovery, which made held runs fail with `wap_launch_context_invalid` ("WAP process catalog does not match launch context").
- phlo: `phlo services init --force` and `phlo services add`/`remove` no longer drop hand edits to generated files without a word. They list each edited file and the lines that changed, name the `phlo.yaml` setting that controls a line when the service declares one (service definitions gain `file_settings`; Trino declares its guardrails, TLS and sign-in lines), point at a file override otherwise, and keep the edited copy in `.phlo/replaced-edits/<time>/` (#1538).
- Step workers for phlo's definitions now start with Python's garbage collector paused, as the `phlo materialize` run process already does. The forkserver pauses it before preloading Dagster, dlt and pandas, and each worker resumes it once its definitions are loaded. Workers for any other code location collect as usual. In a medium lakehouse, materializing 25 small dlt assets went from 43.8 s to 38.5 s.

#### Removed
- phlo-airbyte: the `airbyte`, `airbyte-temporal`, `airbyte-manifest` and
  `airbyte-bootloader` services, the `airbyte` runtime resource, and the
  `AIRBYTE_HOST`, `AIRBYTE_PORT`, `AIRBYTE_SYNC_TIMEOUT_SECONDS` settings (a
  connection's `max_runtime_seconds` bounds its sync).
- phlo: `phlo --quiet`, which never changed any output
- phlo: `TransformationProviderPlugin.get_image_build_args` and the service manifest `build.local_args` key; use an `ImageBuildContribution` instead.
- repo: remove the Amp project plugin (`.amp/`), the Cloudflare GitHub writer
  (`apps/phlo-github-writer`), the Amp workspace scripts (`.agents/setup`,
  `.agents/resume`) and their CI lane
- phlo-dbt: `phlo dbt publishing scaffold --iceberg-schema`, deprecated in 0.20.0; use `--physical-schema`

#### Fixed
- repo: the agent workflows accept the OpenCode client ID as a repository
  variable or secret named `OPENCODE_CLIENT_ID`; a client ID saved as a secret
  was ignored, so every run skipped itself
- repo: agent review comments no longer repeat the hidden review marker when
  the model copies it from its previous comment
- phlo services: `phlo services start` names services that `phlo.yaml` enables
  but no installed package provides any more, and `phlo services remove` can
  remove such a name.
- phlo-airbyte: `phlo airbyte` commands exit non-zero with the reason when
  Airbyte is unreachable or refuses them, instead of crashing.
- phlo-airbyte: the wheel now ships the `airbyte-temporal`, `airbyte-manifest` and `airbyte-bootloader` service definitions, so an install from PyPI can start Airbyte
- phlo: `phlo logs` gives runs whose ids share their start (Airflow's `manual__<time>`) distinct short ids.
- phlo: discovery fails when a provider the project uses cannot set up (for example a dbt project whose manifest cannot be built) instead of quietly leaving its assets out.
- phlo-dbt: dbt runs from the interpreter's environment, so a scheduler started without its virtual environment on PATH still finds it; a failed parse is logged with dbt's output.
- phlo-observatory: Vite 8.4 (fixes a critical advisory in 8.3.5).
- phlo-api: moving the unversioned routes to /api/v1 no longer empties the routers it unmounts them from, so a router included in another app (or a test) keeps its routes.
- phlo: the Dagster console-level sweep no longer fails a run when a live object resolves its class lazily (Airflow's operators import cloudpickle that way).
- phlo-airflow: a WAP batch that started no run is failed instead of published.
- phlo: run reconciliation no longer fails on catalog changes stored with a publisher's outcome (`promoted`, `rejected_quality`, `skipped_quality_evidence_unavailable`); they read as the merge result, so promoted WAP runs finish.
- phlo: a WAP run that merged and cleaned up but was not yet reconciled is retried instead of staying `promotion_pending`.
- phlo: importing Pandera set `PYARROW_IGNORE_TIMEZONE=1` for the whole process, so pyarrow stored timezone-aware datetimes built from Python values at their local wall-clock time as UTC (12:00+02:00 became 12:00 UTC instead of 10:00 UTC). This affected `phlo migrate tables` copies from sources that return non-UTC timestamps, Kafka and Polaris rows built with `Table.from_pylist`, and user code doing the same. Importing phlo now clears the switch, before or after Pandera, unless PySpark (which needs it) is installed
- phlo-duckdb: with TLS on, DuckDB could not reach Nessie's Iceberg catalogue over HTTPS (it ignores SSL_CERT_FILE); it now trusts the stack's CA bundle
- phlo: `phlo backup create` no longer writes every volume archive a second time into the container engine's log. The helper containers streamed whole volumes on stdout and Docker's default `json-file` log driver stored that stream again at about four times its size, which could fill the disk (on WSL 2, the Windows system drive) and crash the machine. Helpers now run with `--log-driver none`.
- phlo: running any phlo command, even `--help` or `--version`, outside a project no longer creates `.phlo/logs` in the current folder; inside a project the log file is created on the first record
- phlo: `phlo authz identity <command> --help` works without `--api-url`
- phlo: help examples keep one command per line, and Markdown code fences no longer show in help
- phlo: commands that need the settings store say to start the stack instead of printing a traceback (`phlo trino` outside a running stack)
- phlo: a command that needs a credential the project never generated now says how to set it and exits 1, instead of printing a traceback (or "Unexpected command failure" with `--json`)
- phlo: `services remove --json` reports `stopped` from what happened and warns when the service could not be stopped, instead of always saying it stopped
- phlo: `test --json` keeps pytest's stderr in the result, and its last line is the error when pytest fails
- phlo: `authz verify --json` names the drifted backends in `errors`
- phlo: `lineage export` and `lineage column` commands now exit 1 with a recovery step when the lineage graph is empty or no lineage database is configured, as their help already said
- phlo: `schema validate` reports a file it cannot load, or one with no schemas, as an error with a recovery step
- phlo: `phlo schema validate` found no schemas in files that use `pandera.pandas` models such as `PhloSchema`, and listed imported base classes as schemas
- phlo: `phlo workflow create` says why it failed when it can't choose an authoring provider (pass `--provider`), instead of only "could not create workflow"
- phlo: services declared inline in `phlo.yaml` now start with a plain `phlo services start` when the local Observatory is set up, and `phlo services ports` lists them
- phlo: a published port without a host port (`127.0.0.1::4566`) no longer stops `phlo services start`
- phlo-nessie: the read-only catalogue warned about `NESSIE_READER_S3_ENDPOINT` when `connect.host` is set even though a bucket outside the stack (the `object_store` block) is reached at its own address; a store inside the stack still gets the warning
- phlo: `phlo connect --reader/--catalog`, `phlo services add/remove` and backup restore regenerated the stack without the project's inline services (`type: inline` in phlo.yaml), so the next start failed with "service has neither an image nor a build context"
- Trino's healthcheck now also waits for Trino to finish starting. Trino reports `ACTIVE` while it is still loading its catalogs, and a query sent then fails with "Trino server is still initializing". Until now the Dagster services happened to start only after Trino and hid this; `phlo upgrade` checking table counts right after a start could hit it.
- phlo-dbt: a dbt project whose model would write over a table one of its sources reads is refused at load instead of replacing the ingested rows
- phlo-duckdb: `phlo duckdb portability` now reports DuckDB date casts of timestamp text, which Trino rejects at run time
- phlo-dlt: an ingestion asset that returns a plain list of rows, a DataFrame or an Arrow table without a pyarrow table schema no longer fails with "Resource name is missing"
- phlo-ducklake: ingestion runs (plain and change-tracking merges) that start together on a new lake no longer fail with "database is locked" or a DuckLake commit conflict, and a failed commit reports its own error instead of "cannot rollback - no transaction is active"
- phlo-dbt: regenerating `profiles.yml` now replaces only phlo's own target output and default target. Targets and profiles a project adds, such as one for another warehouse, are kept, and a profile phlo did not write that is not valid YAML is refused rather than overwritten (#1541).
- phlo-dbt: the dbt compile that runs after `phlo services start` failed in every project, because the hook wrote the dbt profile on the host (with the host's published Trino port) for a compile that runs inside the Dagster container. The changed profile also made the first dbt run after each start parse the whole project again. The hook now leaves the container's profile alone.
- phlo: a relative `@phlo.export` destination is relative to the project folder, not to the process's working directory, so the orchestrator and the CLI find the same published sets
- phlo: `phlo retention run --json` printed a second, failed result when it ran inside the orchestrator container; the container's result is now the command's result
- security: the daily dependency scan no longer blocks on an advisory whose
  only fix is a git commit or an older release line (orjson PYSEC-2026-4406
  has no fixed release for 3.10.6 to 3.13.0); it is reported as a notice until
  a fixed release exists for the locked version
- ci: Renovate updates npm lockfiles with npm 11, as the Observatory image
  build does; npm 12 refused the Tailwind WebAssembly package's bundled
  dependencies, so the weekly update PR carried stale lockfiles
- services: disabling a service also leaves out the default and profile
  services that depend on it. Disabling `minio` for RustFS kept `minio-setup`,
  whose dependency brought MinIO back into the stack
- tests: the DuckDB-reads-Iceberg integration test also works when `MINIO_ROOT_PASSWORD` is set but empty; it sets the credential on the catalog's settings instead of through the environment
- tests: the DuckDB-reads-Iceberg integration test gives the catalog the local MinIO credentials instead of failing on a missing secret before it can skip on an unreachable Nessie
- phlo-dlt: a source whose records hold lists of objects no longer mixes dlt's child-table rows into the parent table. The run is refused with the field names and how to keep them (a JSON column hint or `max_table_nesting=0`).
- phlo-ducklake: reading a fresh project's lake before its first write (for example a staged Sling load's schema probe) no longer fails on the missing catalogue file.
- phlo-dbt: `phlo dbt run`/`compile` and the services compile hook run dbt in the orchestrator container through `python -m phlo_dbt.exec_env`, which resolves the profile there and sets the variables it refers to before starting dbt. Before, a profile with `env_var()` credentials (a bucket data path's keys, or a password-bearing catalogue) failed in the container with "Env var required but not provided".
- phlo, phlo-dbt: `phlo dbt`, the dbt deps/compile hook, `phlo exports`, `phlo semantic query`, `phlo retention` and `phlo services exec` now run commands in the Dagster services as the host user those services run as, not root. Root-owned files they left in dbt `target/`, `/tmp/phlo`, `data/` and `.phlo/` made the next `phlo materialize` fail with permission errors (#1542). `phlo services exec --user root` still runs as root when needed. The dbt hook also uses the project's container backend instead of always calling `docker`. The Dagster entrypoint also hands back what its root bootstrap leaves in the project (the editable install's `*.egg-info`, uv's cache under `.phlo`), and `phlo services start` creates missing bind-mount directories such as `.phlo/nessie` as the host user instead of letting the container engine create them as root.
- File exports (`@phlo.export`) had no way to honour `access_policies`: a writer read tables with its own query, so masked columns and filtered rows left the stack in the files it delivered. `ExportContext.select(table, columns)` now returns SQL with every column mask and the row filter of the table's policy applied, whichever users the policy names, since the files' readers are nobody phlo knows. The export guide shows it; a writer's own query still reads raw data.
- phlo-iceberg: PyIceberg configuration for AWS virtual-hosted requests was refused because path-style access was required
- phlo-trino: catalogues rendered with TLS pointed at `https://minio:9000` whatever the object store
- phlo-delta: a warehouse outside S3 or local disk was handed to Sling as a local file connection
- phlo-api: building the API image with an extra the installed phlo-api does not publish fails again, so a selected provider is never silently left out. Development stacks (`phlo services init --dev`) pass `PHLO_DEV_MODE=true` to the build, where the workspace installs such extras at start.
- phlo: `phlo upgrade` creates the writable directories a service binds before running that service's migration container, so a release that adds a bind (such as `.phlo/editors`) no longer fails the upgrade and rolls back.
- phlo-dlt: an explicit `table_schema` on `@phlo_ingestion` gets the load columns every row carries (`_dlt_*`, and `_phlo_*` with `add_metadata_columns`), so the first load no longer fails with "Unexpected columns"; `schema_policy="drop_extra"` keeps the schema as written (#1599)
- phlo-dlt: a partitioned ingestion whose source returns no rows for the day is an empty `no_data` load instead of a failed run; `quality_checks` still run on an empty frame, and `allow_empty=False` (or `True` for unpartitioned sources) chooses otherwise (#1600)
- phlo-dbt: writing phlo's dbt target no longer re-dumps `profiles.yml`; only
  the changed lines are rewritten, so comments in the file are kept, and a
  profile the user took over (no generated-file line) is not marked as
  generated again
- `phlo services add`, `phlo services remove`, `phlo services init` (`--secure`, `--tls`, `--query-auth`, `--profile`), `phlo services upgrade` and `phlo config upgrade` no longer drop the comments in `phlo.yaml`. They rewrote the whole file from its parsed values, so every comment `phlo init` wrote, and every note the user added, was lost on the first change. Only the lines of keys whose values change are rewritten now, nested keys included; the result is checked to load as the intended settings.
- `phlo dbt publishing scaffold` keeps the comments of an existing publishing file the same way.
- phlo: `phlo services init`, `services add` and `phlo upgrade` no longer rewrite
  `.phlo/authorization/policies.yaml` when they grant the local development
  identity new rights; the grants are appended and the user's comments and
  layout are kept
- `phlo minio migrate-image` no longer refuses a generated stack's MinIO as a
  custom entrypoint: the secret_env wrapper around the image's own `minio`
  entrypoint is kept. Upgrading a 0.20.0 project to the MinIO 0.17.6 image
  stopped at this step.
- A WAP publication interrupted by a crash now finishes when main still sits on
  an earlier run's publication commit; it was left "merge outcome unknown".
- The Trino preview entrypoint no longer uses GNU-only `head -n -1`, which
  failed on macOS hosts.
- phlo-api: committing notebooks to git from Observatory (`PHLO_NOTEBOOK_GIT_COMMIT=1` in `phlo.yaml` `env:`) works in the generated stack. The API image now includes git, `phlo services init` binds the project's `.git` writable into the API (only when opted in; the rest of the project stays read-only), git trusts the mounted project, and the signed-in person is the committer when the repository names none.
- phlo-api: a stale materialization estimate, a run or schedule in the wrong state, or an orchestrator refusal no longer blocks later actions on the same asset, run or schedule
- phlo-api, Observatory: orchestrator-neutral wording where text said Dagster on any orchestrator
- phlo: `phlo services start` no longer gives up on a working Observatory whose home page takes more than 10 s to render (as it did in a lakehouse with about 125 assets): each readiness attempt may now use the time left before the start deadline instead of a fixed 10 s
- With the Observatory enabled, `phlo services start` named only the onboarding services (Observatory, Dagster, Nessie) to Compose, which then started just those and what they depend on. A default service that none of them depends on, such as Superset, was rendered but never started, though a start without the Observatory starts it. The start now also names every rendered service without a Compose profile, so both starts bring up the same services.
- phlo-trino: serve the stack certificate to clients that send no TLS server name, so JDBC and ODBC drivers can verify Trino
- phlo: recreate services when a rotated secret reaches them only through a Compose config, so `phlo secrets rotate` of query passwords takes effect
- phlo-api: install the stack's object store package (MinIO, RustFS or S3) so the API can describe it
- phlo-observatory: show the detail pane on narrow screens on the Metrics semantic layer page
- phlo-dagster: cancelling a `phlo materialize` run stops it. Nothing delivered the cancel to the process running it, so it ran on to the end; the run is now interrupted, ended after 10 seconds if a step does not return, and recorded as cancelled, and `phlo materialize` says it was cancelled.
- phlo: confirming a materialization in `phlo monitor` after another run wrote to the branch shows the refreshed plan to confirm again, instead of an error. Other refusals, such as the same work already in progress, are shown as phlo-api words them.
- phlo-monitor: when runs, phlo-api or services cannot be read, the overview and title say so instead of reading as all good.
- phlo: a table receipt in the run journal no longer lists that table's asset as one of the run's assets.
- phlo: logs from a retried step are filed under the retry's run instead of the parent run.
- phlo-dagster: a failed `phlo materialize` shows the error itself instead of the orchestrator's traceback, and names a partition the asset does not have.
- phlo: a CPU spike event needs the CPU to stay high for three readings, so a single busy sample no longer raises one.
- phlo-api: a job whose owner is stored as JSON `null` no longer lists the owner "null".
- phlo-dagster: cancelling a run stops it. Steps run on threads now get the interrupt at once, and a step stuck in a call that does not return is failed as interrupted after 10 seconds, so the run ends as cancelled instead of staying "canceling" until the step finished.
- phlo-dagster: a cancelled run is recorded as cancelled in the run journal, not as failed; `phlo logs`, `phlo why` and `phlo monitor` say "cancelled", and a run that recorded no finished step says where it ended.
- phlo-dagster: jobs made with `define_asset_job` and schedules made with `build_schedule_from_partitioned_job` in workflow files are loaded; they were silently ignored.
- phlo: `phlo monitor` shows a service line that went quiet as one event, instead of a new one every time its "last seen" age changes.
- `phlo backup` on the DuckLake stack now includes the lake's catalogue and data files (`.phlo/ducklake`); before, a backup held no table data
- `phlo restore` no longer leaves phlo-transform's state newer than the restored tables, which made the engine skip models as up to date
- phlo-dbt: services that start together on one project (Dagster code server, phlo-api) no longer run `dbt parse` at once; one parses while the others wait and reuse its manifest, so startup no longer fails intermittently with `manifest_unavailable`
- pgweb, PostgREST, Hasura, Grafana, the postgres exporter and phlo-observer now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on; before, they connected in plain text (pgweb with `sslmode=disable`). A service's `tls` block can now override its file-delivered credentials (`secret_env`), such as a connection URL.
- `phlo doctor --security` no longer reports Postgres TLS as fine while services still reach it without verifying the CA: `postgres.tls` names them.
- PostgREST and Hasura serve published marts to anonymous callers; they now declare `sign_in`, so `phlo services init --auth` puts them behind the sign-in gateway like the other web UIs.
- `auth.web_ui_without_sign_in` is now judged from each service's own `sign_in` ports rather than a fixed list of service names, and reports a service whose port the gateway does not front even when oauth2-proxy is in the stack. Superset, which has its own login, is no longer reported.
- phlo-trino: publishing marts to Postgres or another publish target no longer copies tables protected by `access_policies` raw; the copy has the masks and row filter applied, as for every reader of the preview server. `apply_access_policies=False` publishes the raw table on purpose
- phlo: `phlo doctor --security` fix hints link the published "Secure the stack" guide instead of a `docs/` path a PyPI install does not contain (#1539).
- phlo: every `PhloError` now links its section of the published troubleshooting guide. The old `docs.phlo.dev` links did not resolve.
- `phlo services init` on an existing project no longer says it created
  `.phlo/docker-compose.yml` when it kept the shared file. When phlo.yaml (or a
  newer phlo) now generates a different one, it says so and names
  `phlo services init --force` (or `phlo upgrade plan`). The guide for
  `query_auth.users` now says `--force`.
- Release publishing waits for PyPI provenance and a newly created GitHub release to become readable, instead of failing a release that did publish
- Polaris and its bootstrap, phlo-catalog, and Airbyte (server, bootloader and Temporal) now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on, instead of in plain text. A test now fails for any packaged service that depends on Postgres without a `tls` block.
- Airbyte: its database migrations failed with `type "public.actor_type" does not exist` once the database had a schema named after the database user (phlo creates `phlo`), because they ran in that schema. Airbyte's JDBC URLs now pin `currentSchema=public`.
- phlo: an observer that is slow or cannot be reached no longer holds back the run journal and the terminal view. Remote observe drains now deliver on their own thread (failed critical events are still spooled and replayed), so `phlo logs --run` and `phlo materialize` show a run's steps and its cause instead of "No steps were recorded for this run"
- phlo-dagster: a run's own events reach the run journal before its result is written, so a short run's steps no longer depend on the process's exit flush (they were lost when it did not finish)
- phlo: `phlo services add` applies the new service's settings to running services (adding the observer or the catalogue now reaches Dagster and phlo-api straight away instead of after the next `phlo services start`)
- phlo-airflow: a development stack puts only the installed packages' mounted sources on the Airflow path, so packages the project does not use no longer load their plugins and warn in every task's run tree
- phlo-dlt: date, decimal and other object-typed validation schema columns were forced to text when staging rows, so the load failed against the table the contract created (`string -> date32`)
- phlo-dlt: staged files from one load that mixed Arrow and row items could not be combined (`_dlt_load_id` dictionary vs string)
- `phlo logs --run` lost the end of a step (its write, checks and outcome) when the step ran in a worker process and the machine was busy. Worker processes end without running `atexit` handlers, so run-journal events still queued for delivery were dropped; on Python 3.12, a worker that exited right after its last event lost all of them. Workers now deliver queued events before they exit.
- A run's journal-only records (such as its outcome) were dropped in a process that had not logged anything before them. The journal now sets telemetry up on first use.
- phlo-superset: publishing the semantic layer no longer deletes metrics people added in Superset to a published dataset; phlo now updates or removes only the metrics it wrote
- phlo-iceberg: pyiceberg's shared worker pool could deadlock when several tables committed at once in one process; nested pool work now runs in the submitting worker
- phlo: a failed `phlo services start --build` in a project with TLS on no longer
  says Trino's generated files are stale and should be refreshed with
  `phlo services init --force`; the check now compares with the files the
  project's settings generate (TLS variants, backup overlays, generated content)
- trino: access rules from `access_policies` and `query_auth` take effect
  without a restart. Both Trino servers re-read them every 10 seconds
  (`security.refresh-period`), and the read-only preview server rebuilds its
  merged rules when `phlo services init` rewrites them, so editing
  `access_policies` and running `phlo services init` revokes access within
  seconds without interrupting running queries or pipelines
- trino: with `access_policies` set and no `query_auth`, Trino refused
  `CREATE CATALOG` and `DROP CATALOG`, so finished WAP runs could not drop their
  branch catalog and stayed "cleanup pending". The generated rules now keep
  catalogs as open as a project without `access_policies`
- phlo-trino: starting Trino no longer makes `.phlo/trino/catalog` owned by
  Trino's container user (uid 1000) on the host. Trino joins the directory's
  group to write dynamic catalogs, and a directory an earlier release took over
  is given back to the user who generated it
- phlo-trino: the wheel now ships the `tls/` folder, so `phlo services init --tls` and `--query-auth` work from a PyPI install (#1537). A test now checks that every `source:` file in every package's service definitions, overlays included, is matched by that package's package data.
- phlo: a service file missing from an installed package now stops `phlo services init` with the package and file named, instead of being skipped with a log line.
- Release checks: the Observatory upgrade acceptance now upgrades from a release whose own init already binds its environments (0.20.0 on), instead of stopping at a reconciliation guard meant for older releases
- phlo-dagster: a WAP `phlo materialize` of an unpartitioned asset no longer sends the default partition to Dagster.
- phlo-dbt: dbt sources that name the lakehouse catalog (`database: iceberg`) read the WAP run's branch instead of the published target; WAP runs always load the seeds they select.
- phlo: exports built in a WAP run become current and are delivered only once the run is published; `phlo.helpers.io` readers read the run's ref.
- phlo: the first scheduled or watched runs on a new lakehouse no longer block each other with `target_hash_drift` (the empty target gets a first commit before branching).
- phlo: a step retried inside a WAP run no longer fails evidence recording, and its run no longer stays `promotion_pending` (`'retrying' is not a valid RunStatus`); reconciliation that keeps failing settles after five ticks.
- phlo-dagster: a watch or cron launch and the queued-launch sensor can no longer launch the same run twice; the queued-launch sensor no longer crashes on a waiting `phlo materialize`; failed, cancelled and aborted runs report `dagster_run_failed`, `dagster_run_canceled` and `dagster_run_aborted`.
- phlo-dlt: an unpartitioned source function no longer needs a `partition_date` argument.
- phlo-airflow: a group DAG (a dbt project) builds only the selected assets, and a WAP task refuses assets its launch did not seal.
- phlo-transform: WAP runs say why models failed; `phlo materialize` under WAP no longer needs the transform engine on the host.
- phlo: phlo errors are shown without a traceback; WAP on a catalog without branches names the catalog and the fix.
- phlo: inside a container, a service name that does not resolve (the service is restarting) is no longer rewritten to `localhost`; a code server or daemon started while Trino restarted kept pointing at itself, and WAP refused every promotion as configuration drift.
- phlo: promoted WAP runs can now reconcile complete. Stages are recorded under the provider that reported them (`evidence_provider` on hook events and observations) instead of all under `hook`, and the WAP profile is composed per run from the orchestrator, the publishing catalogue and the providers the run's assets declare (`phlo/evidence.<provider>` tags) or its evidence shows (ADR 0125).
- phlo-iceberg: snapshots are recorded as `publish` evidence of the run that wrote them (`evidence_scope`).
- phlo-dbt: transform and lineage evidence carries the logical run and project, and dbt's manifest and run results are recorded as artifacts of dbt's transform stage.
- phlo-transform: transform and lineage evidence is recorded under its `transform` provider, its models declare `phlo/evidence.transform`, and the engine's run report is recorded as the transform stage's artifact, so a WAP run that built phlo-transform models can reconcile complete.
- phlo: a run report shows a table write once when the ingestion provider and the table store both record it (same table, ref and snapshot); records that disagree stay separate.
- phlo: a WAP run blocked for launch context drift now names the setting that changed (for example `backend_id`).
- phlo-dlt: Pandera results from a staged contract are recorded as quality results of the run.
- phlo: Ctrl-C on a `phlo materialize` (Dagster or Airflow) waiting in line for an earlier Write-Audit-Publish run now stops the launch inside the stack too; before, it printed "Aborted" and the run still launched and published
- phlo: a launcher that dies while waiting in line no longer blocks later runs of its assets for up to six hours; its place in line lapses within a minute
- phlo: a WAP launch whose launcher died after preparing its branch but before submitting settles as `launch_rejected` (`launch_abandoned`) after ten minutes, its empty branch is deleted, and it can be discarded
- phlo-dagster: a run started or re-executed from the Dagster UI under WAP fails once, without three retries, and says it was not started by phlo
- phlo-api: under WAP, the Observatory's Materialize and Backfill buttons queue WAP launches that Dagster's queued-launch sensor, or Airflow's new `phlo_wap_requests` DAG, prepares and starts; before, they started runs that WAP refused
- phlo: `phlo wap discard` accepts runs held because the same table moved on (`target_hash_drift`) and launches that never started
- phlo: rejecting and then discarding a run no longer flips it back to pending and blocks its assets for six hours
- phlo-airflow: a `phlo materialize` that stopped before starting every planned DAG run (interrupted, or a run failed or timed out without `--keep-going`) no longer publishes the part that ran
- phlo-airflow: a new `phlo_wap_request_sweep` DAG starts Observatory WAP requests whose start was lost, instead of leaving them to hold their assets for six hours
- phlo-dagster: partitioned WAP runs carry the run configuration Dagster derives for their partition; before, they launched with none
- phlo-dagster: `phlo materialize <asset>` with `wap.enabled` failed from the host in a fresh project ("WAP query engine and catalog have different backend endpoints"): the host reaches Nessie on its published port while Trino reaches it inside the stack. The host CLI now runs the launch in the Dagster container, as `phlo materialize` without WAP already does, and passes on who ran it
- phlo-dagster: a WAP launch inside the stack addressed Dagster on its published port (`DAGSTER_PORT`) instead of the port it listens on (3000)
- phlo-dagster: a WAP backfill stops waiting as soon as a partition's run is failed, cancelled or rejected instead of waiting until its timeout.
- phlo: the WAP launch manifest seals the partition key and which assets build it. The worker and promotion refuse a run of another partition, and each asset step refuses a partition other than the one sealed for it.
- phlo-dagster: a WAP selection with partitioned assets and `--no-default-partition` is refused before a branch is created instead of launching without a partition.
- phlo-dagster: watch sensors build the latest partition of partitioned `with_assets` instead of requesting a run without a partition.
- phlo: a plugin cleanup failure during a registry clear is logged after the clear, so the log line can no longer re-enter the clear through the hook bus's first discovery.
- phlo: views published by a WAP run (dbt or phlo-transform `materialized='view'`) no longer break once the run's Trino catalog is dropped. After the merge, promotion points each published view at the target's catalog, and the run's report lists them in `views_rebound`.
- phlo-dagster, phlo-airflow: with TLS on, every orchestrator container gets the object store's TLS `S3_ENDPOINT`, so WAP runs no longer fail with `ICEBERG_INVALID_METADATA` when dbt reads the lake (#1601)
- phlo-trino, phlo-nessie, phlo-polaris: run and generated Trino catalogs take `s3.endpoint` from Trino's own `S3_ENDPOINT`, as the main `iceberg` catalog does, so they can't drift from it
- phlo-airbyte: with TLS on, Airbyte reaches MinIO over HTTPS and trusts the stack CA through the JVM truststore
- WAP runs no longer fail on dbt (and phlo-transform) models materialised as views. A run's Trino catalog is now the main Iceberg REST catalog pointed at the run's branch (`iceberg.rest-catalog.prefix`), instead of Trino's `nessie` catalog type, which cannot create views (issue 1610).
- A WAP run that fails, is cancelled, fails its checks or is rejected drops its Trino query catalog when it ends; its branch is still kept for audit until retention cleans it up.
- `phlo logs --runs` no longer lists entries that stay "running" forever: ids that only correlate events (WAP batches and logical runs, sensor ticks, Airflow's housekeeping DAG runs) are not listed as runs.
- A failed or cancelled WAP run on Airflow is reported as `airflow_run_failed` / `airflow_run_cancelled`, not `dagster_run_...`.
- phlo: extra CA certificates in `.phlo/certs/*.crt` now join the TLS trust bundle and Java truststore every service uses, so the API trusts a corporate proxy's CA like the Dagster containers do
- phlo-sling: `phlo sling run` now carries a connection's `use_bulk: false` into writes, as replications already did, so a warehouse without stage rights no longer fails on the bulk load
- phlo-sling: Sling's first-use binary download notice goes to stderr, so it no longer breaks `--json` output such as `phlo exports deliver --json`
- config: with pydantic-settings 2.16 or later on Windows, settings read a
  second time in the same environment missed every case-sensitive variable
  (such as `PHLO_PROJECT_PATH`), so API audit records from other processes
  were written under the working directory instead of the project
- secrets: `services init` keeps the committed `.phlo/secrets.sops.env` byte
  for byte when it gathers the same secrets in another order, as it does on
  Windows; it re-encrypted the file and changed the shared layout

#### Security
- phlo: an access_policies allow-list may have `tables: []`, holding its users at no table access, so revoking a user's last table no longer drops them back to read access on every table; `phlo services init` and `phlo doctor --security` warn about query_auth read users that no allow-list names while others are limited
- observatory, github-writer: semver 6.3.2 and 7.8.6 (GHSA-rfgr-cjwv-66j6,
  ReDoS in range parsing)
- phlo-duckdb, phlo-ducklake: a Postgres or MySQL DuckLake catalogue whose connection string carries a password no longer writes that password into the project's generated dbt `profiles.yml`. The attach path reaches dbt as an `env_var()` reference, like the bucket keys already did (`EngineAttachment.path_is_secret`).
- minio: image `0.17.6` also builds with Go 1.26.12 and `golang.org/x/net`
  v0.64.0 (CVE-2026-97044, CVE-2026-97047, CVE-2026-97048, CVE-2026-97049,
  CVE-2026-97053), found by the publisher's scan before anything was pushed
- minio: image `0.17.6` moves `klauspost/compress` to v1.20.2
  (CVE-2026-116591) and `go-openapi/swag/yamlutils` to v0.27.1
  (CVE-2026-85280), and rebuilds on an Alpine base with busybox 1.37.0-r32
  and OpenSSL 3.5.10 (CVE-2026-140044, CVE-2026-107494, CVE-2026-124709)

## [phlo 0.20.0 + 45 packages] - 2026-12-11

### Added
- phlo: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo: publish every workspace package with each release (#1308)
- phlo: whole-lakehouse backup and in-place restore (#1327)
- phlo: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo: deliver service credentials as files, not container environment (#1329)
- phlo: versioned, forward-only migrations for the metadata database (#1334)
- phlo: versioned phlo.yaml formats with checked rewrites (#1336)
- phlo: upgrade PostgreSQL across major versions and Nessie in place (#1337)
- phlo: add a read-only security advisor to phlo doctor (#1338)
- phlo: choose the kernel network with notebooks.kernel_network (#1339)
- phlo: optional Trino query guardrails (run time, memory, resource groups) (#1342)
- phlo: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo: encrypt project secrets at rest with SOPS and age (#1335)
- phlo: optional S3 destination with server-side encryption and object lock (#1345)
- phlo: add --allow-unready-production to start production despite failed readiness checks (#1348)
- phlo: let trino.guardrails override the preview Trino query limits (#1349)
- phlo: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo: add opt-in internal TLS for the generated stack (#1347)
- phlo: read table revisions through the table store capability (#1355)
- phlo: opt-in query audit log (#1346)
- phlo: bind services to declared roles instead of naming MinIO (#1353)
- phlo: run quality checks on any query engine (#1354)
- phlo: declare upgrade rules in service manifests (#1356)
- phlo: add opt-in PII pseudonymisation at ingest (#1351)
- phlo: opt-in column masks and row filters through a query-engine capability (#1360)
- phlo: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo: feed environment events from declared event sources (#1366)
- phlo: run notebook SQL on the selected query engine (#1364)
- phlo: local stack on DuckLake and DuckDB (#1406)
- phlo: copy tables between table stores with phlo migrate tables (#1407)
- phlo: run the Observatory Query page on the selected query engine (#1410)
- phlo: read Iceberg tables alongside Trino (#1414)
- phlo: enforce retention on every table store that can support it (#1412)
- phlo: let each SQL cell pick its query engine (#1413)
- phlo: hold WAP publication for human approval (#1411)
- phlo: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo: check only the hardening a project turned on in production readiness (#1420)
- phlo: rotate container logs and cap memory for every service (#1422)
- phlo: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo: add phlo secrets rotate for generated credentials (#1426)
- phlo: qualify nightly rehearsals at production scope (#1427)
- phlo: rotate Polaris principals and query preview passwords (#1430)
- phlo: send alerts from one phlo.yaml setting (#1423)
- phlo: show who sees masked data on a table's Access tab (#1437)
- phlo: expire maintenance plans, make API audit opt-in, and prove the API matrix and /reports (#1439)
- phlo: keep project secrets in OpenBao or Vault (#1438)
- phlo: prove alert delivery and OpenBao secrets in the golden path (#1446)
- phlo: telemetry works out of the box with ClickStack (#1448)
- phlo: Delta tables are queryable through the query engine (#1450)
- phlo: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo: build the Sources page from installed ingestion packages (#1449)
- phlo: make files a first-class source (#1452)
- phlo: validate every ingestion workflow with its own provider (#1455)
- phlo: add a native semantic layer (#1456)
- phlo: support phlo-transform as a tested dbt alternative (#1457)
- phlo: show a run as a tree in phlo logs (#1460)
- phlo: sync Fivetran connections as ingestion assets (#1470)
- phlo: do not retry errors a retry cannot fix (#1471)
- phlo: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo: materialize several partitions in one call (#1476)
- phlo: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo: opt-in sign-in for the stack's query identities (#1478)
- phlo: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo: add phlo why and phlo logs --run --diff (#1474)
- phlo: show what the services did during a run (#1481)
- phlo: make phlo logs show what is running and what is unusual (#1482)
- phlo: keep a step's debug detail only when it fails (#1483)
- phlo-airbyte: deliver service credentials as files, not container environment (#1329)
- phlo-airbyte: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-airbyte: bind services to declared roles instead of naming MinIO (#1353)
- phlo-airbyte: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-airbyte: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-airbyte: hold WAP publication for human approval (#1411)
- phlo-airbyte: rotate container logs and cap memory for every service (#1422)
- phlo-airbyte: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-alerting: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-alerting: send alerts from one phlo.yaml setting (#1423)
- phlo-alloy: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-alloy: rotate container logs and cap memory for every service (#1422)
- phlo-alloy: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-api: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-api: publish every workspace package with each release (#1308)
- phlo-api: whole-lakehouse backup and in-place restore (#1327)
- phlo-api: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo-api: deliver service credentials as files, not container environment (#1329)
- phlo-api: versioned, forward-only migrations for the metadata database (#1334)
- phlo-api: upgrade PostgreSQL across major versions and Nessie in place (#1337)
- phlo-api: choose the kernel network with notebooks.kernel_network (#1339)
- phlo-api: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-api: add opt-in internal TLS for the generated stack (#1347)
- phlo-api: read table revisions through the table store capability (#1355)
- phlo-api: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-api: feed environment events from declared event sources (#1366)
- phlo-api: run notebook SQL on the selected query engine (#1364)
- phlo-api: local stack on DuckLake and DuckDB (#1406)
- phlo-api: run the Observatory Query page on the selected query engine (#1410)
- phlo-api: let each SQL cell pick its query engine (#1413)
- phlo-api: hold WAP publication for human approval (#1411)
- phlo-api: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo-api: rotate container logs and cap memory for every service (#1422)
- phlo-api: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-api: add phlo secrets rotate for generated credentials (#1426)
- phlo-api: rotate Polaris principals and query preview passwords (#1430)
- phlo-api: show who sees masked data on a table's Access tab (#1437)
- phlo-api: expire maintenance plans, make API audit opt-in, and prove the API matrix and /reports (#1439)
- phlo-api: keep project secrets in OpenBao or Vault (#1438)
- phlo-api: telemetry works out of the box with ClickStack (#1448)
- phlo-api: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-api: build the Sources page from installed ingestion packages (#1449)
- phlo-api: make files a first-class source (#1452)
- phlo-api: validate every ingestion workflow with its own provider (#1455)
- phlo-api: add a native semantic layer (#1456)
- phlo-api: support phlo-transform as a tested dbt alternative (#1457)
- phlo-api: sync Fivetran connections as ingestion assets (#1470)
- phlo-api: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-api: opt-in sign-in for the stack's query identities (#1478)
- phlo-api: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-catalog-plugin: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-catalog-plugin: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-clickhouse: deliver service credentials as files, not container environment (#1329)
- phlo-clickhouse: run quality checks on any query engine (#1354)
- phlo-clickhouse: run notebook SQL on the selected query engine (#1364)
- phlo-clickhouse: run the Observatory Query page on the selected query engine (#1410)
- phlo-clickhouse: enforce retention on every table store that can support it (#1412)
- phlo-clickhouse: let each SQL cell pick its query engine (#1413)
- phlo-clickhouse: rotate container logs and cap memory for every service (#1422)
- phlo-clickhouse: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-clickhouse: add phlo secrets rotate for generated credentials (#1426)
- phlo-clickhouse: add a native semantic layer (#1456)
- phlo-clickstack: rotate container logs and cap memory for every service (#1422)
- phlo-clickstack: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-clickstack: telemetry works out of the box with ClickStack (#1448)
- phlo-clickstack: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-core-plugins: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dagster: whole-lakehouse backup and in-place restore (#1327)
- phlo-dagster: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo-dagster: deliver service credentials as files, not container environment (#1329)
- phlo-dagster: versioned, forward-only migrations for the metadata database (#1334)
- phlo-dagster: add opt-in internal TLS for the generated stack (#1347)
- phlo-dagster: bind services to declared roles instead of naming MinIO (#1353)
- phlo-dagster: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-dagster: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dagster: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-dagster: feed environment events from declared event sources (#1366)
- phlo-dagster: local stack on DuckLake and DuckDB (#1406)
- phlo-dagster: hold WAP publication for human approval (#1411)
- phlo-dagster: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-dagster: rotate container logs and cap memory for every service (#1422)
- phlo-dagster: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dagster: add phlo secrets rotate for generated credentials (#1426)
- phlo-dagster: send alerts from one phlo.yaml setting (#1423)
- phlo-dagster: telemetry works out of the box with ClickStack (#1448)
- phlo-dagster: make files a first-class source (#1452)
- phlo-dagster: support phlo-transform as a tested dbt alternative (#1457)
- phlo-dagster: show a run as a tree in phlo logs (#1460)
- phlo-dagster: do not retry errors a retry cannot fix (#1471)
- phlo-dagster: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dagster: materialize several partitions in one call (#1476)
- phlo-dagster: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo-dagster: opt-in sign-in for the stack's query identities (#1478)
- phlo-dagster: add phlo why and phlo logs --run --diff (#1474)
- phlo-dagster: show what the services did during a run (#1481)
- phlo-dagster: keep a step's debug detail only when it fails (#1483)
- phlo-dbt: deliver service credentials as files, not container environment (#1329)
- phlo-dbt: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-dbt: add opt-in internal TLS for the generated stack (#1347)
- phlo-dbt: run quality checks on any query engine (#1354)
- phlo-dbt: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dbt: local stack on DuckLake and DuckDB (#1406)
- phlo-dbt: hold WAP publication for human approval (#1411)
- phlo-dbt: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dbt: show a run as a tree in phlo logs (#1460)
- phlo-dbt: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dbt: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo-dbt: opt-in sign-in for the stack's query identities (#1478)
- phlo-delta: enforce retention on every table store that can support it (#1412)
- phlo-delta: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-delta: Delta tables are queryable through the query engine (#1450)
- phlo-dlt: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-dlt: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-dlt: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dlt: hold WAP publication for human approval (#1411)
- phlo-dlt: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dlt: build the Sources page from installed ingestion packages (#1449)
- phlo-dlt: make files a first-class source (#1452)
- phlo-dlt: validate every ingestion workflow with its own provider (#1455)
- phlo-dlt: show a run as a tree in phlo logs (#1460)
- phlo-dlt: do not retry errors a retry cannot fix (#1471)
- phlo-dlt: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dlt: add phlo why and phlo logs --run --diff (#1474)
- phlo-duckdb: local stack on DuckLake and DuckDB (#1406)
- phlo-duckdb: copy tables between table stores with phlo migrate tables (#1407)
- phlo-duckdb: run the Observatory Query page on the selected query engine (#1410)
- phlo-duckdb: read Iceberg tables alongside Trino (#1414)
- phlo-duckdb: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo-duckdb: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-duckdb: show who sees masked data on a table's Access tab (#1437)
- phlo-duckdb: support phlo-transform as a tested dbt alternative (#1457)
- phlo-ducklake: local stack on DuckLake and DuckDB (#1406)
- phlo-ducklake: copy tables between table stores with phlo migrate tables (#1407)
- phlo-ducklake: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-files: make files a first-class source (#1452)
- phlo-files: validate every ingestion workflow with its own provider (#1455)
- phlo-fivetran: sync Fivetran connections as ingestion assets (#1470)
- phlo-grafana: deliver service credentials as files, not container environment (#1329)
- phlo-grafana: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-grafana: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-grafana: rotate container logs and cap memory for every service (#1422)
- phlo-grafana: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-grafana: add phlo secrets rotate for generated credentials (#1426)
- phlo-grafana: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-hasura: deliver service credentials as files, not container environment (#1329)
- phlo-hasura: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-hasura: rotate container logs and cap memory for every service (#1422)
- phlo-hasura: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-hasura: add phlo secrets rotate for generated credentials (#1426)
- phlo-iceberg: whole-lakehouse backup and in-place restore (#1327)
- phlo-iceberg: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-iceberg: add opt-in internal TLS for the generated stack (#1347)
- phlo-iceberg: read table revisions through the table store capability (#1355)
- phlo-iceberg: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-iceberg: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-iceberg: copy tables between table stores with phlo migrate tables (#1407)
- phlo-iceberg: read Iceberg tables alongside Trino (#1414)
- phlo-iceberg: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-iceberg: show a run as a tree in phlo logs (#1460)
- phlo-kafka: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-kafka: rotate container logs and cap memory for every service (#1422)
- phlo-kafka: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-lineage: versioned, forward-only migrations for the metadata database (#1334)
- phlo-lineage: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-loki: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-loki: rotate container logs and cap memory for every service (#1422)
- phlo-loki: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-loki: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-mcp: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-mcp: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-minio: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-minio: whole-lakehouse backup and in-place restore (#1327)
- phlo-minio: deliver service credentials as files, not container environment (#1329)
- phlo-minio: add a read-only security advisor to phlo doctor (#1338)
- phlo-minio: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-minio: add opt-in internal TLS for the generated stack (#1347)
- phlo-minio: bind services to declared roles instead of naming MinIO (#1353)
- phlo-minio: declare upgrade rules in service manifests (#1356)
- phlo-minio: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-minio: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-minio: check only the hardening a project turned on in production readiness (#1420)
- phlo-minio: rotate container logs and cap memory for every service (#1422)
- phlo-minio: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-minio: add phlo secrets rotate for generated credentials (#1426)
- phlo-nessie: whole-lakehouse backup and in-place restore (#1327)
- phlo-nessie: deliver service credentials as files, not container environment (#1329)
- phlo-nessie: add a read-only security advisor to phlo doctor (#1338)
- phlo-nessie: add opt-in internal TLS for the generated stack (#1347)
- phlo-nessie: bind services to declared roles instead of naming MinIO (#1353)
- phlo-nessie: declare upgrade rules in service manifests (#1356)
- phlo-nessie: feed environment events from declared event sources (#1366)
- phlo-nessie: check only the hardening a project turned on in production readiness (#1420)
- phlo-nessie: rotate container logs and cap memory for every service (#1422)
- phlo-nessie: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-oauth2-proxy: deliver service credentials as files, not container environment (#1329)
- phlo-oauth2-proxy: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-oauth2-proxy: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-oauth2-proxy: rotate container logs and cap memory for every service (#1422)
- phlo-oauth2-proxy: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-oauth2-proxy: add phlo secrets rotate for generated credentials (#1426)
- phlo-observatory: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-observatory: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-observatory: run notebook SQL on the selected query engine (#1364)
- phlo-observatory: run the Observatory Query page on the selected query engine (#1410)
- phlo-observatory: let each SQL cell pick its query engine (#1413)
- phlo-observatory: hold WAP publication for human approval (#1411)
- phlo-observatory: rotate container logs and cap memory for every service (#1422)
- phlo-observatory: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-observatory: show who sees masked data on a table's Access tab (#1437)
- phlo-observatory: build the Sources page from installed ingestion packages (#1449)
- phlo-observatory: validate every ingestion workflow with its own provider (#1455)
- phlo-observatory: add a native semantic layer (#1456)
- phlo-observatory: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-observatory: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-observatory-example: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-observe-plugin: deliver service credentials as files, not container environment (#1329)
- phlo-observe-plugin: rotate container logs and cap memory for every service (#1422)
- phlo-observe-plugin: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-openbao: keep project secrets in OpenBao or Vault (#1438)
- phlo-openmetadata: deliver service credentials as files, not container environment (#1329)
- phlo-openmetadata: rotate container logs and cap memory for every service (#1422)
- phlo-openmetadata: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-openmetadata: add phlo secrets rotate for generated credentials (#1426)
- phlo-otel: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-otel: telemetry works out of the box with ClickStack (#1448)
- phlo-otel: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-pandera: run quality checks on any query engine (#1354)
- phlo-pandera: local stack on DuckLake and DuckDB (#1406)
- phlo-pandera: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-pandera: validate every ingestion workflow with its own provider (#1455)
- phlo-pgweb: deliver service credentials as files, not container environment (#1329)
- phlo-pgweb: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-pgweb: rotate container logs and cap memory for every service (#1422)
- phlo-pgweb: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-polaris: whole-lakehouse backup and in-place restore (#1327)
- phlo-polaris: deliver service credentials as files, not container environment (#1329)
- phlo-polaris: bind services to declared roles instead of naming MinIO (#1353)
- phlo-polaris: check only the hardening a project turned on in production readiness (#1420)
- phlo-polaris: rotate container logs and cap memory for every service (#1422)
- phlo-polaris: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-polaris: add phlo secrets rotate for generated credentials (#1426)
- phlo-polaris: rotate Polaris principals and query preview passwords (#1430)
- phlo-postgres: whole-lakehouse backup and in-place restore (#1327)
- phlo-postgres: deliver service credentials as files, not container environment (#1329)
- phlo-postgres: versioned, forward-only migrations for the metadata database (#1334)
- phlo-postgres: add a read-only security advisor to phlo doctor (#1338)
- phlo-postgres: add opt-in internal TLS for the generated stack (#1347)
- phlo-postgres: declare upgrade rules in service manifests (#1356)
- phlo-postgres: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-postgres: check only the hardening a project turned on in production readiness (#1420)
- phlo-postgres: rotate container logs and cap memory for every service (#1422)
- phlo-postgres: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-postgres: add phlo secrets rotate for generated credentials (#1426)
- phlo-postgrest: deliver service credentials as files, not container environment (#1329)
- phlo-postgrest: rotate container logs and cap memory for every service (#1422)
- phlo-postgrest: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-prometheus: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-prometheus: rotate container logs and cap memory for every service (#1422)
- phlo-prometheus: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-prometheus: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-rustfs: deliver service credentials as files, not container environment (#1329)
- phlo-rustfs: bind services to declared roles instead of naming MinIO (#1353)
- phlo-rustfs: declare upgrade rules in service manifests (#1356)
- phlo-rustfs: rotate container logs and cap memory for every service (#1422)
- phlo-rustfs: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-rustfs: add phlo secrets rotate for generated credentials (#1426)
- phlo-sling: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-sling: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-sling: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-sling: hold WAP publication for human approval (#1411)
- phlo-sling: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-sling: build the Sources page from installed ingestion packages (#1449)
- phlo-sling: validate every ingestion workflow with its own provider (#1455)
- phlo-sling: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-superset: deliver service credentials as files, not container environment (#1329)
- phlo-superset: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-superset: rotate container logs and cap memory for every service (#1422)
- phlo-superset: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-superset: add phlo secrets rotate for generated credentials (#1426)
- phlo-superset: add a native semantic layer (#1456)
- phlo-superset: opt-in sign-in for the stack's query identities (#1478)
- phlo-testing: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-testing: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-testing: keep project secrets in OpenBao or Vault (#1438)
- phlo-traefik: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-traefik: rotate container logs and cap memory for every service (#1422)
- phlo-traefik: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-transform: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-transform: hold WAP publication for human approval (#1411)
- phlo-transform: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-transform: support phlo-transform as a tested dbt alternative (#1457)
- phlo-trino: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-trino: deliver service credentials as files, not container environment (#1329)
- phlo-trino: add a read-only security advisor to phlo doctor (#1338)
- phlo-trino: optional Trino query guardrails (run time, memory, resource groups) (#1342)
- phlo-trino: let trino.guardrails override the preview Trino query limits (#1349)
- phlo-trino: add opt-in internal TLS for the generated stack (#1347)
- phlo-trino: opt-in query audit log (#1346)
- phlo-trino: bind services to declared roles instead of naming MinIO (#1353)
- phlo-trino: run quality checks on any query engine (#1354)
- phlo-trino: opt-in column masks and row filters through a query-engine capability (#1360)
- phlo-trino: check only the hardening a project turned on in production readiness (#1420)
- phlo-trino: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-trino: add phlo secrets rotate for generated credentials (#1426)
- phlo-trino: show who sees masked data on a table's Access tab (#1437)
- phlo-trino: Delta tables are queryable through the query engine (#1450)
- phlo-trino: support phlo-transform as a tested dbt alternative (#1457)
- phlo-trino: show a run as a tree in phlo logs (#1460)
- phlo-trino: opt-in sign-in for the stack's query identities (#1478)

### Changed
- phlo: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo: remove core links to dlt, dbt and other plugins (#1362)
- phlo: key WAP backend identity by provider-declared facts (#1363)
- phlo: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo: keep the phlo-catalog-plugin package name (#1487)
- phlo-api: remove core links to dlt, dbt and other plugins (#1362)
- phlo-api: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-api: keep the phlo-catalog-plugin package name (#1487)
- phlo-catalog-plugin: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-catalog-plugin: keep the phlo-catalog-plugin package name (#1487)
- phlo-core-plugins: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dagster: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dagster: key WAP backend identity by provider-declared facts (#1363)
- phlo-dagster: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-dagster: keep the phlo-catalog-plugin package name (#1487)
- phlo-dbt: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dlt: remove core links to dlt, dbt and other plugins (#1362)
- phlo-iceberg: remove core links to dlt, dbt and other plugins (#1362)
- phlo-nessie: key WAP backend identity by provider-declared facts (#1363)
- phlo-observe-plugin: remove core links to dlt, dbt and other plugins (#1362)
- phlo-openmetadata: remove core links to dlt, dbt and other plugins (#1362)
- phlo-pandera: remove core links to dlt, dbt and other plugins (#1362)
- phlo-polaris: remove core links to dlt, dbt and other plugins (#1362)
- phlo-postgres: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo-postgres: remove core links to dlt, dbt and other plugins (#1362)
- phlo-trino: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo-trino: remove core links to dlt, dbt and other plugins (#1362)
- phlo-trino: key WAP backend identity by provider-declared facts (#1363)

### Fixed
- phlo: block releases only on fixable severe findings that ship (#1301)
- phlo: keep migrated Compose recognised as generated output in upgrade plans (#1305)
- phlo: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo: serve published marts through a read-only anon role (#1309)
- phlo: hold back added services until their required settings exist (#1310)
- phlo: make the first start of a new lakehouse work (init, notebook kernels, Docker down) (#1312)
- phlo: rebuild the notebook kernel image's OS layer on every publish (#1316)
- phlo: fail closed when generated credentials are missing (#1320)
- phlo: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo: keep OpenMetadata's catalog on named volumes across upgrades and backups (#1331)
- phlo: adopt data from stopped containers and drop half-copied volumes on any failure (#1332)
- phlo: honour explicit opt-outs instead of refusing them (#1340)
- phlo: honour explicit opt-outs for the remaining production refusals (#1343)
- phlo: keep sops comments when rewriting encrypted secrets (#1344)
- phlo: allow production Compose layers by explicit opt-out and start postgrest on a fresh database (#1350)
- phlo: pick transform engines through the query engine capability (#1357)
- phlo: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo: warn instead of refusing an explicit window under 7 days (#1369)
- phlo: bump filelock, semver, cross-spawn, minimatch and ws past open advisories (#1401)
- phlo: file one dependency issue per package and close it once the scan clears it (#1402)
- phlo: load phlo services on Windows and repair nightly integration tests (#1403)
- phlo: give native processes their phlo.yaml service environment (#1416)
- phlo: run the start-up schema check against the API's own code (#1421)
- phlo: read asset-check results and event types from real Dagster events (#1424)
- phlo: lock the N-2 upgrade baseline without pinning phlo (#1431)
- phlo: reclaim storage on Nessie tables (#1429)
- phlo: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo: pin the multi-arch phlo-observer image (#1435)
- phlo: remove the unversioned route families in 0.20.0 (#1434)
- phlo: let projects from before 0.19.0 upgrade without false conflicts (#1432)
- phlo: repair the nightly macOS and full integration failures (#1436)
- phlo: repair the API access matrix and /reports golden path steps (#1441)
- phlo: unblock the WAP launch, let local developers read run reports, keep rollback past uv tool state (#1442)
- phlo: pin the engine with redacted setup SQL errors (#1459)
- phlo: add the host user to services a newer release brings in (#1468)
- phlo: generate the key MinIO auto-encryption needs (#1472)
- phlo: run dbt unit tests with their model (#1469)
- phlo: refuse Trino security settings phlo never applied (#1473)
- phlo: stop the nightly hang and the Delta-Trino test failure (#1477)
- phlo: keep generated host overrides in one order across processes (#1479)
- phlo: keep the release PR green after a version bump (#1480)
- phlo: close the remaining logging gaps (#1488)
- phlo: unblock the nightly run and the release dependency scan (#1491)
- phlo: report existing advisories with no fix as notices in the daily scan (#1492)
- phlo: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-airbyte: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-alerting: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-alloy: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-api: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-api: rebuild the notebook kernel image's OS layer on every publish (#1316)
- phlo-api: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-api: honour explicit opt-outs instead of refusing them (#1340)
- phlo-api: honour explicit opt-outs for the remaining production refusals (#1343)
- phlo-api: warn instead of refusing an explicit window under 7 days (#1369)
- phlo-api: reclaim storage on Nessie tables (#1429)
- phlo-api: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo-api: remove the unversioned route families in 0.20.0 (#1434)
- phlo-api: repair the nightly macOS and full integration failures (#1436)
- phlo-api: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-catalog-plugin: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-clickhouse: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-clickstack: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-clickstack: close the remaining logging gaps (#1488)
- phlo-core-plugins: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dagster: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dagster: fail closed when generated credentials are missing (#1320)
- phlo-dagster: load phlo services on Windows and repair nightly integration tests (#1403)
- phlo-dagster: read asset-check results and event types from real Dagster events (#1424)
- phlo-dagster: reclaim storage on Nessie tables (#1429)
- phlo-dagster: close the remaining logging gaps (#1488)
- phlo-dagster: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-dbt: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dbt: pick transform engines through the query engine capability (#1357)
- phlo-dbt: run dbt unit tests with their model (#1469)
- phlo-delta: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-delta: fail closed when generated credentials are missing (#1320)
- phlo-delta: stop the nightly hang and the Delta-Trino test failure (#1477)
- phlo-delta: unblock the nightly run and the release dependency scan (#1491)
- phlo-dlt: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dlt: close the remaining logging gaps (#1488)
- phlo-files: keep the release PR green after a version bump (#1480)
- phlo-grafana: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-grafana: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-hasura: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-hasura: fail closed when generated credentials are missing (#1320)
- phlo-iceberg: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-iceberg: fail closed when generated credentials are missing (#1320)
- phlo-iceberg: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo-iceberg: warn instead of refusing an explicit window under 7 days (#1369)
- phlo-iceberg: reclaim storage on Nessie tables (#1429)
- phlo-kafka: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-lineage: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-lineage: fail closed when generated credentials are missing (#1320)
- phlo-loki: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-mcp: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo-minio: keep migrated Compose recognised as generated output in upgrade plans (#1305)
- phlo-minio: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-minio: fail closed when generated credentials are missing (#1320)
- phlo-minio: generate the key MinIO auto-encryption needs (#1472)
- phlo-nessie: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-nessie: fail closed when generated credentials are missing (#1320)
- phlo-nessie: reclaim storage on Nessie tables (#1429)
- phlo-nessie: unblock the nightly run and the release dependency scan (#1491)
- phlo-oauth2-proxy: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-oauth2-proxy: hold back added services until their required settings exist (#1310)
- phlo-observatory: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observatory: bump filelock, semver, cross-spawn, minimatch and ws past open advisories (#1401)
- phlo-observatory-example: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observe-plugin: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observe-plugin: pin the multi-arch phlo-observer image (#1435)
- phlo-openmetadata: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-openmetadata: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-openmetadata: keep OpenMetadata's catalog on named volumes across upgrades and backups (#1331)
- phlo-otel: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-pandera: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-pgweb: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-polaris: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgres: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgres: fail closed when generated credentials are missing (#1320)
- phlo-postgrest: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgrest: serve published marts through a read-only anon role (#1309)
- phlo-postgrest: fail closed when generated credentials are missing (#1320)
- phlo-postgrest: allow production Compose layers by explicit opt-out and start postgrest on a fresh database (#1350)
- phlo-prometheus: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-rustfs: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-rustfs: fail closed when generated credentials are missing (#1320)
- phlo-sling: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-sling: fail closed when generated credentials are missing (#1320)
- phlo-superset: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-testing: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-testing: fail closed when generated credentials are missing (#1320)
- phlo-transform: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-transform: pick transform engines through the query engine capability (#1357)
- phlo-transform: pin the engine with redacted setup SQL errors (#1459)
- phlo-trino: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-trino: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo-trino: refuse Trino security settings phlo never applied (#1473)

### Contributors
Thanks to our contributors for this release:
- @iamgp (598 commits)

### Release notes

#### Added
- phlo-duckdb: enforce `access_policies` column masks and row filters on notebook SQL, asset previews and table previews, including through lake views
- phlo: turn on alerts with one opt-in `alerts:` key in phlo.yaml (`alerts: ${ALERTS_URL}`); the stack alerts on failed runs, failed quality checks, runs held for approval, failed `phlo backup create` and unhealthy or recovered services (ADR 0104)
- phlo: `alert_destination` and `alert_source` capability families, so plugins choose destinations by URL and add alert sources without changes to core
- phlo: services can declare `project_code_networks`, and a service with `enabled_by` and no `companion_of` joins the stack whenever its phlo.yaml key is set
- phlo-alerting: Slack, PagerDuty, SMTP email and generic JSON webhook destinations chosen by URL, a `service_health` alert source, and the opt-in read-only `alerts-docker` proxy
- phlo-dagster: `phlo_alerts` sensor, registered and running whenever phlo.yaml sets `alerts`
- phlo: opt-in approval before publish. `approve=True` on ingest, publish and transform decorators (the `phlo:approve` tag or `meta.phlo.approve` on dbt and phlo-transform models), or `wap.require_approval` for every run, holds an audited WAP candidate until a person approves it with `phlo wap approve`, the API or Observatory's WAP tab; decisions are bound to the exact candidate and kept in the run's evidence
- phlo: rotate every service's container logs (10 MB x 3 by default) and give every bundled service a memory limit, so one service cannot fill the disk or exhaust the host's memory. Change or remove them in phlo.yaml with `infrastructure.logging`, `infrastructure.memory_limits` and `services.<name>.memory` / `services.<name>.logging`
- phlo-catalog-plugin: `phlo catalogue sync` and the pipeline hook describe each table from the project's asset declarations (the `asset` capability): description, owner, consumers, SLA, layer, retention, dbt column docs, `pii` columns (classification `pii`, tag `pii:<action>`), column masks from `access_policies` and declared upstream assets
- phlo-catalog-plugin: the Observatory catalogue edits a column's classification and tags, and shows the owner and layer declared in code
- phlo-catalog-plugin: a live test runs the catalogue in a fresh lakehouse in the nightly live-packages lane
- ci: nightly and on-demand crash recovery test on a live stack: kills the catalog, object store, query engine and orchestrator mid-ingest, mid-WAP write, mid-publish and while a run waits for approval, then checks for partial publishes, lost or duplicated rows and a clean resume (`scripts/benchmarks/crash_recovery.py`, docs/reference/crash-recovery.md)
- phlo: a step that fails keeps its debug detail. While a step runs, debug-level log lines from phlo and from the project are held in memory; a successful step throws them away and a failed one writes them to the run, each under the stage and at the time it was written. `phlo logs --run <id> --verbose` (or `--level debug`) shows them, and the default view says how many lines were kept. Nothing extra reaches the console or log files, third-party libraries keep their own level, and `PHLO_RUN_KEEP_DEBUG=false` turns it off
- phlo-delta: tables written to Delta Lake are queryable through the project's query engine straight away. The table store announces each table it creates and the engine registers it; with Trino the table appears as `delta.<schema>.<table>` with no `register_table` call by hand.
- Query engines can implement the optional `FileTableRegistrar` capability to make tables of catalog-less formats queryable. Trino implements it for Delta Lake.
- phlo-delta is a supported optional package: a nightly live run ingests into Delta Lake in a fresh project and queries the result.
- phlo-iceberg: let DuckDB read Iceberg tables read only through the REST catalog and object store PyIceberg uses, as catalog `iceberg`, so a stack can query the same tables from Trino and DuckDB
- phlo: `EngineAttachment` carries session secrets, a default schema and the remote locations an engine reads (`EngineSecret`)
- ci: add a nightly DuckLake stack lane (`run_golden_path.py --stack ducklake`) that runs a fresh `phlo init --stack ducklake` project through dlt ingestion, quality rules, dbt with tests, and queries through the DuckDB CLI, the API and the Observatory Query page
- phlo-files: new package that makes files a first-class source. `phlo.ingest.files` catalogues files from folders, SFTP, S3, Azure, GCS and IMAP mailboxes, extracts text and rows into tables with lineage to the exact file version, and reruns on change through a sensor. Parsers plug in through the `phlo.file_parsers` entry point. The Observatory Sources page offers a Files source when the package is installed (phlo-api extra `files`).
- phlo: `RunSpec.watch` (`WatchSpec`) lets an asset declare a change check that the Dagster adapter turns into a sensor.
- phlo: ingestion providers can declare that they load Python rows (`build_row_asset`), so other packages can write tables without depending on a specific provider. phlo-dlt implements it.
- phlo-fivetran: new preview package that makes Fivetran connections phlo ingestion assets. `@phlo.ingest.fivetran("<connection id>")` starts a sync (or, with `schedule="fivetran"`, records each sync Fivetran schedules through a sensor), waits for it, fails closed on failed, paused or unknown states, and records the landed tables as lineage. `phlo fivetran` lists connections, their tables (with a dbt sources block) and status, and syncs one by hand. The Observatory Sources page offers a Fivetran source when the package is installed (phlo-api extra `fivetran`). Credentials are project secrets; phlo never changes a connection.
- release: the golden path now moves the running stack's secrets into a real OpenBao server and recreates the stack from them, then delivers a `phlo alerts test` alert and a failed WAP check alert from the Dagster daemon to a webhook configured by one `alerts:` setting; the support manifest's evidence for phlo-openbao and phlo-alerting points at these demonstrations
- phlo-ducklake: DuckLake table store and catalogue (Parquet on local disk, SQLite catalogue by default), with snapshots, schema policies, retention, compaction and Observatory table history
- phlo-duckdb: DuckDB query engine on the selected table store, read-only notebook SQL, dbt-duckdb profiles and `phlo duckdb query|tables|portability`
- phlo: `phlo init --stack ducklake` and the `phlo[ducklake]` extra for a project with no storage services; service manifests can declare optional roles with `uses:`
- phlo: `phlo logs` with no arguments shows what is running now (each run's stage, how long it has taken and how long it usually takes) and what is unusual in the last hour: failed runs, numbers outside the range of earlier good runs, services that went down, kinds of line a service never wrote before, a service writing far more than usual, and regular lines or scheduled assets that have gone missing. Services with nothing to report are one line. `--since` widens the window and `--json` emits it as data
- phlo: `phlo logs --follow` keeps going after that view, printing every run's stages and your own log lines as they happen and each new unusual thing once
- phlo: steps and stages note in the run journal when they begin, so a run view can name the stage under way and a run that was cut off is described by the stage it was in
- phlo: the background recorder learns what each service normally writes (the shape of each line, how often, and how many lines per ten minutes; not the lines themselves) under `.phlo/runs/normal/`
- phlo-api: opt-in durable API audit with `api.audit: true` in phlo.yaml, in any mode. Every access denial and every permitted change is sealed into the metadata audit log, and a permitted change whose record cannot be written is refused with `503`. `phlo services init` generates `PHLO_AUDIT_HMAC_KEY`.
- release: the golden path demonstrates the API's `401`, `403` (with its audit record) and `503` responses, and the Observatory acceptance visits `/reports`.
- phlo-dagster: `phlo materialize` builds several partitions in one call, in the order given (`--partition a,b`
  or `--partition-range START..END`), loading the definitions once; it stops at the first failure unless
  `--keep-going` is passed, and reports each partition's outcome (also in `--json`)
- phlo: `phlo migrate tables --from <store>` copies tables between table stores (for example DuckLake to Iceberg), with schemas, NOT NULL columns and partitioning, checking row counts on both sides; stores take part by implementing `TableTransferStore`
- phlo-ducklake, phlo-iceberg: export and import tables for `phlo migrate tables`
- phlo-duckdb: `phlo duckdb portability` flags incremental models with a `unique_key` and no `incremental_strategy`, which dbt-trino appends instead of replacing
- phlo: a service can declare the shape of a generated secret with `generate: {format: "name:{base64:32}"}` on the variable; a conditional block's trigger set to `off`, `false`, `0` or `no` now counts as unset
- Monitoring tools plug in through a new `monitoring_source` capability. A package registers what its tool offers: links into its UI (`MonitoringLinks`) and reading the logs it collected (`LogReader`). ClickStack, Loki, Grafana and Prometheus each ship one
- phlo-clickstack: `/api/v1/logs` reads run and asset logs from ClickStack, with nothing to configure once `phlo services add clickstack` has run
- phlo-api: the log endpoints take a `store` parameter to choose the log store when a project runs more than one, and `/api/v1/logs/connection` names the store that answered
- phlo-api: `grafana`, `loki` and `prometheus` extras, added to the API image when the project runs that service
- phlo-api, phlo-observatory: each notebook SQL cell can pick which installed query engine it runs on, so a notebook can read Trino and ClickHouse (or any engine with a read-only path) side by side; cells that pick none keep running on the selected engine
- phlo: service manifests can hand settings to every enabled client of a kind (`client_settings` and `client_of`); phlo-clickhouse hands the API its credentials, so notebook cells read ClickHouse with no manual setup
- phlo-api: run Observatory notebook SQL on the selected query engine through a declared `read_only_query` capability instead of assuming Trino
- phlo-clickhouse: add a read-only notebook query path with server-side row and time limits and cancellation
- phlo: add opt-in data retention. A `retention={"column": "event_ts", "keep": "400d", "snapshots": "30d"}` argument on the dlt, Sling and Airbyte ingestion decorators, a `phlo/retention` key in a dbt model's `meta`, and a `retention:` block in `phlo.yaml` for other tables delete rows older than the window and optionally expire old table history. The table store declares `supports_row_delete` and `supports_snapshot_expiry` (Iceberg does); with none installed the run fails with an error built from what is installed. A `phlo_retention` Dagster job and daily schedule appear only when a policy is configured, `phlo retention run [--dry-run]` runs it, and `phlo doctor --security` lists `data.retention` while none is set. Off by default; nothing is deleted without the argument
- phlo, phlo-trino: add opt-in column masks and row filters: an engine-agnostic top-level `access_policies` list in `phlo.yaml` declares, per table, `column_masks` (SQL expressions) and a `row_filter` for chosen users. A new `access_policy_enforcer` capability lets a query engine declare that it enforces them; `phlo-trino` does, with Trino's file-based access control on the main Trino and merged into the read-only preview Trino so Observatory's Query page cannot bypass them. Off by default; a project without the key renders unchanged, the key fails clearly when no installed engine enforces it, and `phlo doctor --security` reports `data.access_policies` at `info` while it is missing (ADR 0084)
- phlo: add opt-in PII pseudonymisation at ingest, engine-agnostic: a `pii` argument maps columns to `hash` (keyed HMAC-SHA256), `drop` or `redact` before rows reach a queryable table, with the policy recorded in asset metadata. `pii` and `on_schema_change` are implemented once in `phlo.ingest_policies`; each ingestion provider declares `ingestion_support` (`in_flight`, `staged` or `none`) and the shared resolver accepts or refuses a policy from that declaration. phlo-dlt applies them in flight and phlo-sling now supports both on a private staged parquet load; phlo-airbyte, whose destination Phlo never sees, is refused from its declaration. The key is a generated per-project secret (`PHLO_PII_HASH_KEY`); a missing key fails the run, never an unkeyed hash. Off by default
- phlo-pandera: quality checks run on any installed query engine. `backend=` names a `query_engine` capability (Trino and ClickHouse ship one) or in-process `duckdb`, and when omitted uses the project's configured default; engines implement the new `TabularQueryEngine` contract (`query` and `is_nan`) instead of pandera special-casing Trino and DuckDB. Default behaviour is unchanged: with Trino installed, checks still run on Trino
- phlo-api: table history, schema, snapshot and rollback reads go through the project's `table_store` capability instead of importing `phlo_iceberg`. Stores implement the new `TableRevisionStore` contract (`get_catalog` and `rollback_table`); Iceberg does, a store without it fails closed with a clear 503, and Iceberg is the declared `table_store` family default so behaviour is unchanged
- phlo: add opt-in internal TLS (`phlo services init --tls` or `tls: {enabled: true}` in `phlo.yaml`): a local CA and per-service certificates in `.phlo/certs`, PostgreSQL, MinIO, Nessie and Trino served over TLS, and the stack's clients verifying them; `phlo doctor --security` reports TLS off and certificates expiring within 30 days
- phlo-trino: add an opt-in query audit log: `trino.audit_log` in `phlo.yaml` records who ran which SQL on Trino and on the preview Trino (time, duration, rows, bytes, success or error) through Trino's HTTP event listener into `.phlo/audit/trino`, with optional `retention_days`; read it with `phlo audit queries --user --since --status --limit`. Off by default; a project without the key renders unchanged, and `phlo doctor --security` reports `trino.query_audit_log`
- phlo-trino: `trino.guardrails.preview` overrides the read-only preview Trino's 20s query run time (and sets its memory limit) for Observatory's Query page and notebook SQL; unset keeps the bundled limits
- phlo-trino: add optional query guardrails: a `trino.guardrails` block in `phlo.yaml` sets Trino's maximum query run time and memory and, with `resource_groups`, separates pipeline and interactive sessions with Trino's file-based resource groups. Off by default; a project without the block renders unchanged, and `phlo doctor --security` points at the key
- phlo: add `phlo doctor --security`, a read-only security advisor that lists the hardening options a project has left off and the flag or `phlo.yaml` key that turns each on; `--json` uses the shared envelope and `--strict` exits non-zero on warnings. Provider packages contribute checks through the new `security_advisor` capability family; MinIO, Trino, Postgres and Nessie ship checks
- phlo-observatory: group the sidebar into Observe, Data and Build, and let UI extensions add actions to asset pages and panels to Settings
- phlo-catalog-plugin: add a Catalogue action on asset pages and a catalogue status panel in Settings
- phlo: keep a project's secrets in an external secret manager, opt-in with `secrets: {provider: ...}` in phlo.yaml; `phlo secrets use <provider>` moves them there and `phlo secrets use file` moves them back. Backups record the manager's version and restore puts it back.
- phlo-openbao: new secret backend for OpenBao and HashiCorp Vault (KV v2) with token or AppRole sign-in; included in `phlo[defaults]` and `phlo[ducklake]`.
- ci: nightly and on-demand live run of every supported optional package in a fresh `phlo init` lakehouse (`.github/workflows/live-packages.yml`): Hasura, PostgREST, Traefik (open and behind sign-in), Superset, RustFS in place of MinIO, ClickHouse, Sling, lineage and the MCP server are started with `phlo services start` and asked to do their job. A package joins the run by shipping a test module marked `pytest.mark.live`
- phlo-testing: `phlo_testing.live` harness for tests that need a real project and running containers
- docs: generated package support page (`docs/reference/package-support.md`) listing every package as supported, preview or development only, with whether `phlo[defaults]` installs it and its release-set version; regenerated from `registry/support/v1.json` with the other references and at release
- phlo-openbao: full README covering sign-in (token and AppRole), settings, policy, behaviour, backups and troubleshooting
- phlo-catalog-plugin: add the opt-in `catalog` service (phlo-catalog), pipeline hooks that record tables, models, columns, lineage and run, quality and contract signals, `phlo catalogue status | sync | export-yaml`, and the Observatory Catalogue extension
- phlo-api: proxy `/api/v1/catalog/*` to an enabled data catalogue service
- phlo-observatory: host installed UI extensions in the sidebar, command palette and `/extensions/<name>`, and group Settings into feature and extension tabs
- phlo-dbt: report the `schema.table` behind each dbt asset on transform and lineage events
- phlo: `phlo init --transform phlo-transform` starts a project on the Phlo Transform engine instead of dbt (adds the new `phlo[transform]` extra, selects the provider, writes a `phlo.toml` workspace); dbt stays the default
- phlo: optional `SessionQueryEngine` query-engine capability (`EngineSession`) that tells another SQL tool how to open its own session; Trino and DuckDB implement it
- phlo-dagster, phlo-api: images compile the phlo-transform engine from the revision the installed package pins (`PHLO_TRANSFORM_REF`, set by `phlo services init`), and a set `build.local_args` value builds the image locally instead of pulling it
- phlo-transform: nightly and pull-request lane runs a fresh phlo-transform project end to end on Trino/Iceberg/Nessie and on DuckLake
- ci: nightly platform lanes run the golden path on arm64 Linux and on rootless Podman, start a fresh project's services on macOS through Colima, run the workspace tests natively on Apple Silicon macOS, and check that every service image ships linux/amd64 and linux/arm64
- support: the support manifest lists macOS, arm64 Linux and rootless Podman as tested
- phlo: `phlo services start --ready-timeout SECONDS` waits longer for services to turn ready on slow hosts, such as a small container VM
- phlo: `phlo services preflight --production --live` runs the runtime attestation against the running stack: it fetches the identity provider's signing keys and compares phlo-managed grants on each selected backend with the RBAC policy
- phlo: `phlo support status` names the release gates that have not passed yet and points to `phlo services preflight --production` for the deployment
- release: the nightly and manual release rehearsals qualify the candidate at production scope (`scripts/release_golden_path.py --qualification production`), so they also run the live production readiness preflight on the candidate's stack, the evidence the support manifest's release gates rest on. PR rehearsals keep the scope the manifest requires
- phlo: opt-in sign-in for the stack's query engines (`query_auth: {enabled: true}`, recorded by `phlo services init --query-auth` together with `tls`). Services declare a `query_identity` (user, read or write access, generated password secret) and an engine declares `query_auth`; core hands the engine one identities file
- phlo-trino: with `query_auth` on, Trino accepts only passwords over HTTPS, from the identities `admin`, `phlo-dagster`, `phlo-api` (write) and `superset` (read), with access rules by group and no impersonation. `phlo trino`, the Trino resource, candidates, dbt profiles, the API's Query page and Superset sign in with their own identity, and `phlo secrets rotate` changes each password
- phlo: `CatalogLiveMetadata` capability, through which a catalog that keeps references lists the table metadata that is still live; Nessie implements it
- phlo-iceberg: orphan-file cleanup executes an exact, token-bound deletion set, through `phlo operations maintenance plan --operation orphan_cleanup`, the continuity API and scheduled maintenance, and refuses when the catalog cannot prove which states are live
- ci: PR validation rejects commits authored or committed under a coding tool's identity, or carrying its co-author trailers or attribution lines, so squash merges never pick them up
- phlo-delta: enforce retention on Delta tables (age-based delete, and vacuum for `snapshots`)
- phlo-clickhouse: enforce retention on ClickHouse tables with a synchronous delete; no history is kept, so `snapshots` needs no extra step
- phlo: a retention policy can name the table store that holds its table with `store`, so projects that write to several stores retain each table where it lives
- phlo: add `phlo secrets rotate`, which replaces generated credentials in the project's secrets and in the services that keep them (PostgreSQL role, Superset, Grafana, OpenMetadata, Polaris), restarts and checks the stack, and undoes everything if a step fails; works with encrypted secrets
- services: each generated secret declares how it rotates (`rotate:` in the service manifest: restart, apply/verify functions, or refuse with a reason)
- phlo-polaris: `phlo secrets rotate` resets the writer and reader principals through Polaris's management API and saves them to `.phlo/polaris-principals.json`
- phlo-api: the generated Query page preview Trino's passwords are derived from a new generated `PHLO_V1_PREVIEW_PASSWORD_KEY`, which `phlo secrets rotate` rotates (password files and server hashes re-derived before the restart, then checked)
- phlo: `phlo why <asset or run>` says why an asset or a run failed: the recorded error and where it was raised, then, labelled as guesses, the numbers furthest from normal and warnings seen for the first time, then whether anything was written and what to run next. It reads the project's run journal and needs no service
- phlo: `phlo logs --run <id> --diff` compares a run with the last good run of the same steps: what is the same, what changed (judged against up to ten earlier good runs), what is new and what is missing
- phlo-dlt: the extract stage records how many rows and files it produced
- phlo: `phlo logs --run` shows what the project's services did while the run was going: a container that exited, was killed, ran out of memory, restarted or turned unhealthy, with the stage that was under way, the service's last lines before it went down, and the warnings and errors other services wrote in the run's time window
- phlo: a run whose container ran out of memory, or went down before any step reported, is listed as failed with that as its cause. `phlo materialize` prints it in place of the orchestrator's stack trace
- phlo: `phlo why` lists services that went down during the failed run under its guesses, and rules out those that were just as down in the last good run
- phlo: while services are up, a small background process on the host records container exits, kills, memory kills and restarts to the run journal, because container runtimes forget them within minutes. It stops by itself when the project has no containers; `infrastructure.record_service_events: false` in `phlo.yaml` turns it off
- phlo: container runtimes can provide the `ContainerActivity` capability (events, container state and limits, output by time window); the Docker and Podman backends do
- phlo: `phlo logs --run <id>` shows a run as a tree: each step, every attempt, the stages inside it, and the log lines, queries and commits under each stage, ending with the cause of a failure (the error, the stage, the line of your code that raised it, and what never ran). It takes a run id, the start of one, `last` or `last-failed`; `phlo logs --runs` lists recent runs
- phlo: every project keeps a run journal in `.phlo/runs` that these commands read. It needs no extra service and nothing leaves the project; set `PHLO_RUN_JOURNAL=false` to turn it off, and `PHLO_RUN_JOURNAL_DAYS` (default 14) for how long it is kept
- phlo: `phlo.log("message", key=value)` writes a line into the run you are in. Your own `logging` calls (INFO and up) and `print` output inside an asset are captured the same way
- phlo: `phlo logs --all` names the raw output of every service explicitly
- phlo-trino: queries phlo starts carry the run, step and asset as client tags, and their events record what Trino read
- phlo-iceberg: snapshots record the run, step and asset that wrote them as snapshot properties
- phlo-dlt: an ingestion reports its extract, validate and write stages
- ci: add a scale benchmark that runs Phlo at its documented scale envelope on a live stack every night, and on demand, and fails when a step exceeds its budget (`scripts/benchmarks/scale_envelope.py`)
- phlo: opt-in scheduled backups: `phlo backup schedule enable|disable|status` installs `phlo backup run` in cron or Task Scheduler, records `backup.schedule`, and `phlo doctor` reports a failed or missed run
- phlo: opt-in backup pruning with `backup.retention` (`keep_last`, `keep_days`, `remote`) and `phlo backup prune [--apply]`; the newest set and sets an upgrade can roll back to are always kept, and archived WAL no kept base backup needs is removed
- phlo: opt-in online backups (`backup.online`, `phlo backup create --online`): services declaring `phlo.backup.online` keep running, so only the API and Observatory pause briefly
- phlo: opt-in point-in-time recovery for PostgreSQL (`phlo backup pitr enable`, `phlo restore --to TIME`): WAL archiving through the PostgreSQL service's `backup.pitr` overlay and a base backup in every set
- phlo: an opt-in semantic layer. Semantic models and metrics (simple, ratio, derived) are defined once in `semantic/*.yml`, in dbt's shape, and compiled to the selected query engine's SQL dialect. They are served by `/api/v1/semantic` (catalogue, compile, query), by `SELECT … FROM semantic.metrics` in the Query page and notebook SQL cells, and by `phlo semantic validate|list|compile|query|publish`. Queries run through the engine's read-only path, so access policies and masking apply.
- phlo: `semantic_sink` capability for BI tools that take semantic models as datasets.
- phlo-superset: publishes each semantic model as a dataset with its metrics (`phlo semantic publish`, and on `phlo services start`).
- phlo-observatory: the Metrics page shows the semantic layer and runs its metrics by dimension and time grain.
- phlo-observatory: an Access tab on the asset page shows which columns are masked, the row filter, who is restricted, and what a named user sees on each engine
- phlo-api: `GET /api/v1/tables/{table_name}/access` describes a table's `access_policies` and where each engine applies them
- phlo: `access_policy_enforcer` specs declare `surfaces` (where the policies apply and to whom), declared by `phlo-trino` and `phlo-duckdb`
- phlo-api: `GET /api/v1/authoring/source-kinds` lists the source kinds the installed packages can add
- phlo-dlt: declare the reviewed CSV upload as a source kind, so the upload option appears only when a package provides it
- phlo: the plugin API has a version (`phlo.plugins.base.PLUGIN_API_VERSION`, 1.0); plugins declare the range they support in `PluginMetadata.plugin_api`, and discovery refuses a plugin that declares none or excludes the running version
- phlo: `phlo.deprecation` helpers name the removal release and replacement, and count each use
- phlo: `phlo upgrade plan --allow-untested-path` accepts an upgrade of more than two release lines
- phlo-api: every unversioned route family is served under `/api/v1` (`/api/v1/config`, `/api/v1/plugins`, `/api/v1/logs`, `/api/v1/service-definitions` and the rest)
- docs: stability and upgrade policy (ADR 0100)
- phlo-clickstack: telemetry works from the first start. `phlo services add clickstack` is the whole setup: the stack gives Dagster and the Phlo API the collector's address and a generated ingestion key, and the API a generated read-only account to serve run traces from. Nothing is set in `phlo.yaml`
- phlo-clickstack: the OpenTelemetry collector ports are published (`CLICKSTACK_OTLP_GRPC_PORT`, default 14317; `CLICKSTACK_OTLP_HTTP_PORT`, default 14318)
- ci: nightly live runs of phlo-clickstack and phlo-otel in a fresh lakehouse
- phlo: a service manifest can list `unsupported_env` settings with what to use instead; setting one is an error rather than silently ignored

#### Changed
- phlo: `access_policies` require the selected query engine to declare `access_policy_enforcer`; only that engine checks the masks' dialect
- phlo-api: the Observatory table-preview endpoint refuses a protected table unless the engine's preview applies the policies
- phlo: `phlo[defaults]` and `phlo[ducklake]` include phlo-alerting, now in the supported core
- phlo-alerting: `phlo alerts test`, `list` and `status` use the phlo.yaml destinations, and `test` exits non-zero when delivery fails
- phlo-catalog-plugin: the pipeline hook sends each run's events as one batch, logs the events the catalogue could not apply, and sends lineage as the full upstream set of each table, so an input a model stops reading leaves the catalogue
- phlo-catalog-plugin: requires phlo-catalog with partial pushes (a field left out keeps its stored value) and metadata schema step 2 (column tags and classification set by people)
- phlo-dlt: rows sharing a unique key in different staged files of one load are now handled like duplicates within one file (with Iceberg, the load fails unless `deduplication_order_by` says which row wins), instead of the arbitrary file order deciding
- phlo-dbt: dbt seeds are no longer daily partitioned. A seed is one table that a partitioned run loads at most
  once, and phlo reloads it only when its file, config or relation changed since its last load (or on a full
  refresh of the seed); its tests still run when the load is skipped.
- phlo-duckdb: a locked-down read-only query can reach the attached store's own remote locations and nothing else; a store DuckDB can read but not write says so
- registry: phlo-ducklake and phlo-duckdb move from preview to supported optional packages, backed by the DuckLake stack lane
- ci: the daily dependency scan files one issue per vulnerable package instead of one per advisory and version, keeps it current, and closes scan issues once a complete scan no longer finds them
- phlo: capability discovery registers resource providers before asset providers
- phlo-dbt: a generated profile follows the selected query engine and a changed profile re-parses the manifest; a user's own profile is still kept
- phlo-api: asset previews use the selected engine's read-only path when it is not Trino
- phlo: an asset with retries retries only failures Phlo recognises as temporary (a dropped connection, a timeout or other network error, an HTTP 5xx, 408, 425 or 429, a database driver's connection error, an S3 client connection error) and the new `phlo.exceptions.RetryableError`; any other error, including one Phlo does not recognise such as a crashed worker process, fails at once with its own message and why it was not retried
- phlo: `phlo logs` with no arguments no longer prints container output. `phlo logs --all`, naming a service, any raw-output option (`--tail`, `--until`, `--timestamps`, `--backend`) and `phlo services logs` still do
- phlo: `phlo services stop` and `phlo services restart` note in the run journal that the services were stopped on request, so that is not reported as unusual
- phlo: maintenance plans expire one hour after they are made, and their confirmation token is a digest of the whole plan. Apply refuses an expired, edited or expiry-less plan.
- phlo: the production preflight audit-key check follows `api.audit` or regulated mode, not whether a key happens to be set.
- Core and the API no longer name Grafana, Loki, Prometheus or ClickStack. Dashboard, log and metric links come from the monitoring sources the project runs, so a project shows every dashboard it has (ClickStack and Grafana together) instead of the first one found, and no link to a tool it does not run
- phlo-api: `/api/v1/logs` answers 503 `backend_unavailable` when the project has no log store, and 400 naming the choices when it has several and none was chosen. It used to assume Loki at `http://loki:3100`
- phlo-loki: the LogQL query code moved from phlo-api into phlo-loki. Filter values are now escaped before they reach LogQL
- phlo-prometheus: the metric in a query link is URL-encoded
- phlo: an asset with retries no longer retries an error the same input repeats on every attempt (`ValueError`, `TypeError`, `KeyError`, validation and configuration errors, pandera schema errors, strict contract and domain quality failures, HTTP 4xx other than 408, 425 and 429, or the new `phlo.exceptions.NonRetryableError`); it fails at once with the original message. Connection errors, timeouts, HTTP 5xx and unknown errors are still retried (#1464)
- phlo-api: label notebook SQL cells with the selected query engine; stored `trino` cells keep working and keep their schedule signatures
- phlo: `phlo services upgrade` reads each service's `upgrade` declaration (`retain_storage`, `image_change`, `label`, `instructions`) instead of hard-coding MinIO, PostgreSQL and Nessie rules. Those services declare the same rules as before; RustFS now keeps its objects across upgrades like MinIO, and any third-party service can declare its own
- phlo: service manifests declare roles (`provides` / `requires`, ADR 0082). MinIO and RustFS provide `object_store`; Trino, Nessie, Polaris, Dagster and Airbyte require it and read its endpoint and credentials instead of naming MinIO. `phlo services remove minio` and `phlo services add --service rustfs` now move the lake to RustFS. The default stack is unchanged apart from `depends_on` order, and Trino catalogs read `s3.endpoint=${ENV:S3_ENDPOINT}`
- phlo-api: classify every ingestion asset without a declared layer as bronze
- support: phlo-clickhouse, phlo-rustfs, phlo-superset and phlo-mcp move from preview to supported optional, on the strength of their live runs. A supported optional package must now name a live proof the nightly runs
- ci: the nightly no longer turns red when no hosted macOS Apple Silicon runner picks up the platform job; it warns instead. A platform job that started and failed or was cancelled still fails the nightly
- phlo-transform: supported optional (was development only); targets come from the query engine's session, so models build into DuckLake on the DuckLake stack, and nothing names an engine
- phlo-transform: `phlo transform install` builds the pinned engine revision with cargo; `--release VERSION` downloads a published release
- phlo-transform: the engine targets DuckDB 2.0.1, matching the DuckLake format phlo projects write
- phlo: plugins no longer import each other or core telemetry helpers; they reach one another through declared capabilities (`quality_backend`, `coordination_lock`, `operation_control_store`, `orchestrator_launcher`), enforced by import-linter
- phlo: production readiness (`phlo services preflight --production`, and the production `phlo services start`) checks only the hardening a project turned on: sign-in, TLS, signed audit, managed backend grants and separate workload identities. Anything left off is reported as `not_enabled`, with a warning where it matters, and passes; anything turned on is checked and fails closed. A fresh `phlo services init --production` stack now passes
- phlo: the backend readiness check covers the selected services whose providers register a readiness adapter, instead of a fixed list of backends
- phlo: production readiness accepts service tokens (`PHLO_AUTHENTICATION_PROVIDER=service_token` with `PHLO_AUTH_SERVICE_TOKENS`) as a verified sign-in provider, as regulated startup already does
- phlo: a protected backend whose published ports are all bound to loopback passes the readiness port check with a warning instead of failing; ports on any other address still fail
- phlo-api: the Observatory Query page, its catalog browser, saved queries and readiness run on the selected query engine's read-only path instead of assuming Trino; engines declare catalog listing, explain and setup checks as optional capabilities
- phlo-duckdb: list, describe and explain DuckLake tables read-only for the Query page
- phlo: generated stacks assert the single API process the Query page needs whenever phlo-api runs one worker, and local development sign-in gets Query page rights with phlo-api
- release: the support manifest's `security`, `run_evidence`, `maintenance` and `golden_path` release gates are passed, on a production-scope release rehearsal of `main` on amd64 and arm64 that ran every golden-path demonstration, including the live production readiness preflight (recorded in `docs/reference/release-qualification.md`). Production readiness stays `false` until a release is cut from qualified artifacts, so `production.status` is `required_before_release`
- release: the `secure_production_deployment` entry no longer says the live readiness stage is unimplemented; it lists what the live stage does not probe yet
- ci: Renovate opens one weekly PR for all minor, patch, digest and lock file updates; major upgrades wait for approval on the Dependency Dashboard; security fixes still open immediately
- phlo-dlt: a failed Pandera contract says how many rows failed ("1,430 of 5,000 rows failed") in its error; the failing values are not included
- phlo-dagster: `phlo materialize` shows each stage, warning and line of your own output as it happens. A failed run prints its tree and cause instead of "Last output", and points at `phlo logs --run`
- phlo-dagster: `phlo materialize` with a name that matches no asset says so and suggests the asset you meant
- phlo-observatory: build the Add a source options from the source kinds that installed ingestion packages declare, and remove the hard-coded tiles (lab systems, databases, folders, email) that could not be used
- phlo-sling: name the replication source fields `table_name` and `unique_key` like every other source kind (`target_table` and `primary_key` are still accepted)
- phlo: the API image gets an extra for every installed ingestion provider it has one for (`sling`), so installing phlo-sling adds its source kind to the Sources page
- phlo: `phlo upgrade plan` blocks an upgrade more than two release lines ahead and names the release to step through
- phlo-mcp: calls only `/api/v1` routes
- phlo: the local Observatory development identity may read services, observability, maintenance metrics and logs through `/api/v1` (`phlo services upgrade` adds the grants to existing development stacks)
- support: phlo-clickstack moves from preview to supported optional; every supported optional package now has a nightly live run
- phlo-clickstack: depends on phlo-otel, the exporter that feeds it
- phlo-api: no longer names ClickStack in its service manifest. It is a client of whichever telemetry service the stack runs (`client_of: [telemetry, observability]`), and its image gets a provider extra for each such service the project runs
- phlo-otel: requires OpenTelemetry 1.36 or newer
- services: a service hands settings to its clients only when it starts with the project. Every installed profile service is rendered into the Compose file, so an installed monitoring package the project never added no longer points Dagster or the API at an address nobody answers. Add it with `phlo services add` (or `phlo services init --profile`) to switch it on
- security: the merge-queue and daily dependency scans report an existing advisory that has no fixed version yet as a notice (`unfixed`) instead of failing; it blocks again as soon as a fix is published, as unfixed container findings already do (ADR 0063)
- phlo: workflow validation (`phlo workflow check`, `phlo validate-workflow` and the Sources page) now works for every installed ingestion provider. A shared check imports the workflow file, finds the assets each provider registered and checks their cron expressions; each ingestion package adds its own checks through the optional `IngestionProviderPlugin.check_workflow`. Sling and files sources created from the Sources page are now validated instead of showing "Not validated".
- phlo: the `workflow_validation` capability now validates schema files only; `WorkflowValidator.validate_workflow_file` is removed.
- phlo-api: CSV upload readiness and loading use whichever installed package offers an upload source, instead of importing `phlo_dlt` by name.
- phlo-sling: workflows created from the Sources page no longer write an unused `<table>_sling.yml` file.

#### Deprecated
- phlo-dbt: `phlo dbt publishing scaffold --iceberg-schema`, removed in 0.21.0; use `--physical-schema`

#### Removed
- phlo-api: the `loki_url` query parameter on the log endpoints, which existed only to be refused. The log store address is server-side configuration and no parameter can set it
- `DefaultObservabilityBackend` no longer takes `grafana_url`, `prometheus_url` or `loki_url`
- phlo-api: remove the 67 deprecated `/api/observatory` routes, as ADR 0053 decision 3 scheduled for 0.20.0. The HTTP API reference's legacy route replacements table lists the `/api/v1` route that replaces each one, or `None`.
- phlo-api: remove the unversioned `/api/authoring`, `/api/backends`, `/api/config`, `/api/continuity`, `/api/contracts`, `/api/loki`, `/api/maintenance`, `/api/observability`, `/api/plugins`, `/api/registry` and `/api/services` routes. Each is served under `/api/v1` (`/api/loki` as `/api/v1/logs`, `/api/registry` as `/api/v1/plugin-registry`, `/api/services` as `/api/v1/service-definitions`); the HTTP API reference's unversioned route replacements table lists every route.
- phlo: the unused `phlo.plugins.SemanticLayerProvider` and `phlo.plugins.SemanticModel` sketch, replaced by `phlo.semantic` and the `semantic_sink` capability.
- phlo-trino: the `TRINO_AUTH_TYPE`, `TRINO_LDAP_*`, `TRINO_OAUTH2_*`, `TRINO_HTTPS_ENABLED`, `TRINO_HTTPS_KEYSTORE_PATH` and `TRINO_ACCESS_CONTROL_*` settings, which phlo never applied to Trino. Setting one now stops `phlo services init` and `phlo services start` with the supported route (`phlo services init --tls` for HTTPS, `access_policies` for access control); the security advisor no longer reports them as hardening (#1465)

#### Fixed
- phlo-dagster: the incident sensor now opens an incident for a failed asset check; it read the check result from the wrong place on real Dagster events and never saw a failure
- phlo-dagster: run evidence now reads each Dagster event's type, so real runs record their start, steps, checks and success instead of only unknown events, and check stages carry their asset and pass or fail result
- phlo-dlt: an ingestion staged as several files (DLT file rotation or several load packages) is written in one table commit; it was committed file by file, so a crash part-way through left part of the load published
- phlo-dagster: a WAP publication interrupted after recording its intent (code server or catalog killed) no longer stays at `merge_outcome_unknown` forever; the promotion sensor settles it from the catalog, publishing the audited candidate exactly once
- phlo-dagster: runs whose worker process died no longer show as running forever. Run monitoring fails launched runs the code server no longer executes (new `PhloRunLauncher` in the generated `dagster.yaml`), and `phlo materialize` runs record their process so a dead one is failed when the webserver restarts or the next `phlo materialize` starts
- phlo-dagster: an unpartitioned asset in a partitioned run no longer receives the run's partition key.
- phlo-dbt: dbt unit tests (`unit_tests:` in YAML) now run with their model in every phlo dbt build, grouped or single; a failing unit test fails the model with the unit test's message instead of the run succeeding without it (#1463)
- phlo-dagster: `phlo status` no longer reports Trino, MinIO and Nessie as down on stacks that do not run them, such as the DuckLake stack
- phlo: `phlo services start` in a fresh development project no longer stops with "the metadata database schema needs a migration": the check runs against the API's mounted sources, and a check that cannot run says why instead of asking for a migration
- phlo: `phlo services upgrade` and `phlo services start` add the host user to services a newer release brings in (such as `dagster-code`) when a project's `.phlo/overrides/compose.host.yaml` was written by an older release, keeping the file's existing values; before, `dagster-code` could not read the secrets file after an upgrade (#1467)
- phlo-api: the run-log regex filter no longer counts the time its worker takes to start against the evaluation deadline, so the first filter on a slow or busy host no longer fails with `regex_evaluation_timeout`
- phlo: logging could deadlock when one thread's log record made the hook bus discover plugins while another thread
  registering plugins logged; the log router no longer holds its handler lock while it dispatches
- phlo-dagster: `phlo status` shows each asset's last run (success, failed, cancelled or running), when it was last written and its freshness, read from Dagster's record of every run, instead of "unknown" for every asset; an asset that never ran shows "never run"
- phlo: services in a generated stack report themselves by their own name (`dagster`, `dagster-code`, `dagster-daemon`, `phlo-api`) in logs, run events and OpenTelemetry resources instead of all saying `phlo`. Compose sets `PHLO_SERVICE_NAME` on every service that runs Phlo; `PHLO_SERVICE_NAME`, then `OTEL_SERVICE_NAME`, then `PHLO_LOG_SERVICE_NAME` name any other process
- phlo: info logs reach ClickStack. Log destinations can take a lower level than the console with `PHLO_LOG_EXPORT_LEVEL`; ClickStack sets `INFO` for the services that export to it, and the console and log files keep `PHLO_LOG_LEVEL` (warnings by default)
- phlo-dagster: a short `phlo materialize` no longer spends most of its time starting up (about 24 s down to 11 s for a 2 s asset in a fresh lakehouse): one asset runs in the materializing process instead of a second worker process that loaded every definition again, the process exits without tearing down the interpreter, and the CLI loads only the extension that provides the command
- phlo-dagster: `phlo logs` no longer shows a run that has just finished under NOW for up to half a minute. The run's executor notes its result in the run journal the moment the last step reports, instead of the run waiting for the daemon's run-status sensor
- phlo: regulated mode now writes API audit to a durable sink; before, it had none, so permitted API changes could not satisfy their durable-audit requirement.
- phlo: the local Observatory development identity (`--observatory-dev`) can read durable run reports, so `/reports` shows them instead of `403`.
- phlo: backup and restore leave `.local` tool state (such as uv's credentials store a root container wrote under `.phlo/dagster`) in place, like `.cache`, so `phlo upgrade rollback` no longer stops on a file the operator cannot remove.
- phlo: telemetry no longer deadlocks when observe-core logs a warning while it starts, such as when it cannot create its spool folder. `phlo materialize` run inside the dagster container with a root-owned home hung before launching the run.
- phlo-iceberg: snapshot expiry and orphan-file cleanup (`phlo operations maintenance plan`,
  the API and the table helpers) honour an explicit window shorter than 7 days with a warning
  instead of refusing it. A non-positive window, or one shorter than a `minimum_retention_hours`
  the caller set, is still refused
- phlo-minio: `MINIO_AUTO_ENCRYPTION: "on"` now works. Phlo generates `MINIO_KMS_SECRET_KEY` (a static key in the shape MinIO reads) into the project's secrets and passes it to MinIO only while encryption is on, so new objects are stored with SSE-KMS; the security advisor reports encryption as ok only when that key exists, and `phlo secrets rotate` refuses to rotate it (#1466)
- phlo: `phlo services start --native` now gives each native process its `services.<name>.environment` values from phlo.yaml, as the Docker containers already get them
- phlo-nessie: give Nessie two minutes to start before failed health checks count, so a slow machine (such as a 4-CPU Colima VM) no longer marks it unhealthy while it is still starting
- security: the release dependency scan no longer stops with "assessment unavailable" when an advisory's GitHub alias isn't published on OSV yet; the advisory counts as unrated instead
- phlo-transform: the execution adapter follows the project's query engine by name. Before, any engine with a host (ClickHouse included) was driven with the Trino adapter at that host; an engine phlo-transform has no adapter for now fails with a message naming it
- phlo-dbt: without `DBT_QUERY_ENGINE_TYPE`, generated dbt profiles target the project's query engine (adapter, host and port from its capability) instead of always Trino; explicit `DBT_QUERY_*` settings still win
- phlo: `phlo services init --force` keeps the project's `services.enabled` / `services.disabled` lists instead of bringing removed default services back
- phlo: schema contracts, transform references and full refresh now read what each asset declares (`asset_type`, landed tables, `phlo/full_refresh`, see `phlo.capabilities.asset_roles`) instead of checking for dlt and dbt. Sling, Airbyte and Kafka sources and Phlo Transform models now get contracts and transform references; dbt declares full-refresh support, so dbt projects behave as before
- phlo-observe-plugin: pin the phlo-observer 0.2.3 image to its multi-arch index (linux/amd64 and linux/arm64), so the observer runs natively on Apple Silicon and arm64 Linux hosts
- phlo-traefik: `phlo services add traefik` no longer needs sign-in. The ingress depended on oauth2-proxy unconditionally, so it refused to start in a project without `--auth`
- phlo-oauth2-proxy: the sign-in middlewares are declared by the sign-in service, not by phlo-api, so protected routes no longer answer 404 when phlo-api is not running
- phlo-sling: the starter replication written by `phlo sling init` targets the `PHLO_POSTGRES` connection that exists (it named `POSTGRES`), and the MinIO and RustFS connections carry their bucket, which Sling requires
- phlo-lineage: `phlo lineage` commands run from the project folder find the project database through project settings and generated secrets; they read only the process environment and failed on a fresh project
- phlo-clickhouse: the health check asks `127.0.0.1`, not `localhost`. On Docker hosts where `localhost` resolves to IPv6 first the server was reported unhealthy forever and `phlo services start` failed
- phlo: the "host port already in use" error points at `env:` in `phlo.yaml`, not the legacy `.phlo/.env.local`
- docs: the package reference no longer lists a stale `defaults` extra (it missed phlo-alerting, phlo-oauth2-proxy and phlo-openbao); support status now comes from the generated page
- phlo-transform: the pinned engine no longer repeats DuckDB's error detail when its setup SQL fails, because that detail can quote credentials from the setup statements
- phlo-transform: a Trino password is passed to the engine in its environment, never on its command line
- phlo-transform: a `.phlo/bin` engine built for another operating system (a macOS build seen from a Linux container) no longer shadows the engine in the image
- phlo: services whose healthcheck runs an inline script (dagster-code, phlo-api, Dagster, the observer and others) turn healthy on Podman: such healthchecks are now rendered as `CMD-SHELL`, because Podman's Docker-compatible API splits exec-form arguments on whitespace
- phlo: `phlo services start` on Podman with docker-compose as its compose provider now says to start the Podman API socket instead of failing with a Docker API connection error
- phlo: when `phlo services start` timed out while inspecting the containers, it reported every service as "not created"; it now reports the last state it saw
- dev: the development workspace installs on arm64 Linux (pymdx, which has no aarch64 wheel, is skipped there; docs builds install it as a tool)
- tests: the backup archive digest test runs the shell digest under the C locale, as the helper container does, so it holds on macOS
- phlo: `phlo services preflight` and the production start load provider plugins first, so the backend readiness check no longer reports every adapter missing
- phlo-trino: backend readiness compares managed Trino grants like the other backends, and no longer needs `TRINO_ROLE`
- phlo: the static readiness stage no longer contacts the identity provider while loading plugins, so an unreachable JWKS is reported by the live stage instead of crashing the preflight
- phlo: backend readiness adapters (Postgres, MinIO, Nessie, Trino, Polaris) report a backend phlo has never synced grants to as `not_applicable` instead of drift, and no longer require container-only credential variables on the operator host
- phlo-nessie: the live Nessie check honours `NESSIE_HOST` instead of always calling localhost
- phlo-trino: guardrails and query audit settings under internal TLS rendered over the plain HTTP coordinator properties
- phlo-iceberg: retention `snapshots` windows and table maintenance now free object storage on Nessie tables, where snapshot expiry never found anything to remove and Trino refused with "GC is disabled"; files no branch, tag or in-window commit still reaches are deleted
- phlo, phlo-iceberg, phlo-trino: a `retention` `snapshots` window shorter than 7 days is honoured with a warning instead of refused, since it is the user's explicit choice; Trino lowers the Iceberg connector's `expire_snapshots_min_retention` for that expiry only. Other maintenance calls still refuse below the floor
- phlo-superset: re-encrypting stored connection secrets under a new key finds Superset 6's encrypted columns
- phlo-dagster: a step retried inside a run reports each retry as its own attempt. Every retry used to log "Hook failed: core.core_run_evidence ... replayed with different attempt or payload"
- phlo: an error of an immutable type (such as a failed Pandera contract) raised inside an asset is reported as itself, not as "TypeError: super(type, obj)"
- phlo-dlt: ingestion sources that yield Arrow tables or pandas DataFrames now load; DLT did not add its `_dlt_load_id` and `_dlt_id` columns to them, so every table store refused the merge
- phlo-iceberg, phlo-ducklake: accept dictionary-encoded columns, as DLT stages them, as their plain value type
- phlo, phlo-dagster: contract refresh before `phlo materialize` discovers capabilities once instead of once per table, refreshes only the ingestion tables a list of asset keys names, and no longer runs again in every step process; with 300 assets each step had spent about two and a half minutes on it
- phlo-clickhouse: read-only queries use standard outer-join semantics (`join_use_nulls`), so an unmatched joined column is NULL rather than the type's default, as on other engines.
- phlo: creating a source from Observatory works in a fresh lakehouse. The local development user may write source files into its own project, and the API mounts `workflows/ingestion`, `workflows/schemas` and `tests` writable (the rest of the project stays read-only)
- phlo-api: development mode runs the workspace phlo-pandera, so created source files are validated
- phlo-dlt: the REST API scaffold no longer fails when the project's `pyproject.toml` is read-only, and counts packages a `phlo[...]` extra already brings in
- phlo-sling: generated assets pass `update_key` (incremental replication failed to load without it), and incremental mode without one is refused before any file is written
- phlo-observatory: only the files a provider names are validated after creating a source, instead of every Python file under `workflows/`
- phlo: generated host overrides list each service's identity settings in one fixed order, so an upgrade from a release without `dagster-code` no longer fails with "Plan is stale or changed" when it re-renders the files in a new process
- phlo-otel: log export crashed on every record with OpenTelemetry 1.46 (`LogRecord` no longer takes `trace_id`); trace ids are now passed as a context, which every supported release accepts
- phlo-clickstack: an unset `CLICKSTACK_QUERY_USER` no longer sends an empty user name, which ClickStack rejected
- phlo: `phlo upgrade plan` no longer treats every generated service file of a pre-0.19.0 project as an operator edit; the installed release renders its files again, and the review compares against that
- phlo: a file rewritten by a step the upgrade plan names (such as `phlo minio migrate-image`, run with the target release) still matches the generated file it came from
- phlo: backup and restore leave tool caches (`.cache` directories) out, so a root-owned cache left by a 0.18 Dagster container no longer makes `phlo upgrade rollback` fail
- phlo-sling: workflows created from the Sources page or `phlo workflow create` defined a replication function without the run-context argument Sling passes, so every run failed with a `TypeError`.
- phlo: `phlo workflow check` no longer fails on workflows whose provider has no schema file (Sling, files).
- phlo-sling: a replication that names no destination (no `target_conn`, `object` or target override), which is what the Sources page writes, failed with "Sling replication requires a destination object". It is now staged and committed to the project's table store, like a replication with `pii` or `on_schema_change`.
- phlo: `phlo services` commands load on Windows again; the backup project lock uses msvcrt there instead of the POSIX-only fcntl

#### Security
- phlo-duckdb: the read-only path refuses two-part names that reach another attached database, such as the DuckLake catalogue
- phlo-catalog-plugin: the catalogue follows the lakehouse's sign-in: with `phlo services init --auth` (or any sign-in provider) it runs hardened, trusting the same identity provider, and stays open otherwise; `PHLO_CATALOG_AUTH_MODE` still sets it explicitly
- phlo-catalog-plugin: `phlo services init` generates `PHLO_CATALOG_INGEST_TOKEN` and `PHLO_CATALOG_PROXY_KEY` (both rotatable with `phlo secrets rotate`); the catalogue accepts pushes only with the token in hardened mode
- phlo-api: the `/api/v1/catalog` proxy no longer forwards the caller's credentials; it signs a 60-second token naming the caller and the action phlo allowed, so the catalogue records who changed what
- phlo: the data catalogue has its own RBAC actions, `data_catalog.read` and `data_catalog.edit`, instead of sharing Nessie's `catalog.read` and `catalog.manage`
- deps: bump filelock to 4.3.3, semver to 3.2.1, cross-spawn to 7.1.2, minimatch to 11.0.10 and ws to 8.23.1 to clear open advisories
- phlo-dlt: refuse REST API base URLs that carry credentials, query parameters or fragments when writing workflow files
- phlo-sling: write people's values into generated workflows as Python string literals and YAML instead of splicing them into code
- phlo-clickstack: the image's `api` and `worker` database accounts, whose passwords are published, are removed. Phlo reads through a read-only account with a generated password

## [phlo 0.17.0 + 38 packages] - 2026-09-22

## [phlo 0.19.0 + 39 packages] - 2026-11-15

### Added
- phlo: add phase-1 v1 identity, environments, services and events (#1040)
- phlo: add durable incident management endpoints (#1042)
- phlo: add phase-3 asset overview endpoints (#1044)
- phlo: add phase 4 jobs and runs API (#1045)
- phlo: add phase 5 query workspace (#1046)
- phlo: add phase 6 administration and audit (#1047)
- phlo: add branch workflows for unified API (#1048)
- phlo: finish Observatory cutover and signed staging promotion (#1049)
- phlo: add OIDC authentication with oauth2-proxy (#1050)
- phlo: replace legacy UI in Phlo (#1051)
- phlo: separate merge, maintenance and immutable release contracts (#1068)
- phlo: publish complete local file export sets (#1074)
- phlo: add shared service-file overrides across providers (#1076)
- phlo: enforce explicit write schema policies (#1075)
- phlo: replay-safe immutable history ingestion (#1077)
- phlo: build Phlo-owned images for GHCR publication (#1080)
- phlo: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo: complete bounded remaining unified client contracts (#1112)
- phlo: align public vocabulary and enforce service topology (#1104)
- phlo: add validated history adoption (#1137)
- phlo: add shared role catalog and guided member setup (#1144)
- phlo: configure environments and persistent onboarding (#1145)
- phlo: provision isolated authenticated query preview (#1138)
- phlo: reviewed stack upgrades and installed acceptance scaffold (#1141)
- phlo: add feature readiness and isolate optional failures (#1142)
- phlo: run phlo-transform workspaces as Phlo assets (#961)
- phlo: update an existing agent draft pull request (#1167)
- phlo: let maintenance resolve dependency fixes (#1168)
- phlo: add lakehouse authoring and operational workflows (#1174)
- phlo: add a source-to-report reference lakehouse (#1179)
- phlo: enforce explicit event-time freshness promises (#1197)
- phlo: add dataset grain and aggregate reconciliation rules (#1198)
- phlo: carry bounded data intervals through Dagster and DLT (#1199)
- phlo: permit gate-backed 1.0 release claims in the support manifest (#1221)
- phlo: add v1 resources for read-only observatory capabilities (#1233)
- phlo: add v1 package install plan and apply resources (#1232)
- phlo: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo: use the full-colour gradient phlo mark (#1257)
- phlo-alerting: replace legacy UI in Phlo (#1051)
- phlo-api: add phase-1 v1 identity, environments, services and events (#1040)
- phlo-api: add durable incident management endpoints (#1042)
- phlo-api: add phase-3 asset overview endpoints (#1044)
- phlo-api: add phase 4 jobs and runs API (#1045)
- phlo-api: add phase 5 query workspace (#1046)
- phlo-api: add phase 6 administration and audit (#1047)
- phlo-api: add branch workflows for unified API (#1048)
- phlo-api: finish Observatory cutover and signed staging promotion (#1049)
- phlo-api: add OIDC authentication with oauth2-proxy (#1050)
- phlo-api: replace legacy UI in Phlo (#1051)
- phlo-api: build Phlo-owned images for GHCR publication (#1080)
- phlo-api: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo-api: complete bounded remaining unified client contracts (#1112)
- phlo-api: align public vocabulary and enforce service topology (#1104)
- phlo-api: add shared role catalog and guided member setup (#1144)
- phlo-api: configure environments and persistent onboarding (#1145)
- phlo-api: provision isolated authenticated query preview (#1138)
- phlo-api: add feature readiness and isolate optional failures (#1142)
- phlo-api: run phlo-transform workspaces as Phlo assets (#961)
- phlo-api: add lakehouse authoring and operational workflows (#1174)
- phlo-api: add v1 resources for read-only observatory capabilities (#1233)
- phlo-api: add v1 package install plan and apply resources (#1232)
- phlo-api: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo-dagster: add durable incident management endpoints (#1042)
- phlo-dagster: add phase-3 asset overview endpoints (#1044)
- phlo-dagster: add OIDC authentication with oauth2-proxy (#1050)
- phlo-dagster: replace legacy UI in Phlo (#1051)
- phlo-dagster: add shared service-file overrides across providers (#1076)
- phlo-dagster: configure environments and persistent onboarding (#1145)
- phlo-dagster: run phlo-transform workspaces as Phlo assets (#961)
- phlo-dagster: add lakehouse authoring and operational workflows (#1174)
- phlo-dagster: carry bounded data intervals through Dagster and DLT (#1199)
- phlo-dbt: replace legacy UI in Phlo (#1051)
- phlo-dbt: run phlo-transform workspaces as Phlo assets (#961)
- phlo-delta: build Phlo-owned images for GHCR publication (#1080)
- phlo-dlt: replace legacy UI in Phlo (#1051)
- phlo-dlt: enforce explicit write schema policies (#1075)
- phlo-dlt: replay-safe immutable history ingestion (#1077)
- phlo-dlt: add lakehouse authoring and operational workflows (#1174)
- phlo-dlt: carry bounded data intervals through Dagster and DLT (#1199)
- phlo-grafana: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: replace legacy UI in Phlo (#1051)
- phlo-iceberg: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: enforce explicit write schema policies (#1075)
- phlo-iceberg: replay-safe immutable history ingestion (#1077)
- phlo-iceberg: add validated history adoption (#1137)
- phlo-kafka: enforce explicit write schema policies (#1075)
- phlo-mcp: configure environments and persistent onboarding (#1145)
- phlo-mcp: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo-minio: build Phlo-owned images for GHCR publication (#1080)
- phlo-minio: run phlo-transform workspaces as Phlo assets (#961)
- phlo-nessie: finish Observatory cutover and signed staging promotion (#1049)
- phlo-nessie: replace legacy UI in Phlo (#1051)
- phlo-oauth2-proxy: add OIDC authentication with oauth2-proxy (#1050)
- phlo-oauth2-proxy: configure environments and persistent onboarding (#1145)
- phlo-observatory: finish Observatory cutover and signed staging promotion (#1049)
- phlo-observatory: replace legacy UI in Phlo (#1051)
- phlo-observatory: complete bounded remaining unified client contracts (#1112)
- phlo-observatory: add shared role catalog and guided member setup (#1144)
- phlo-observatory: configure environments and persistent onboarding (#1145)
- phlo-observatory: add feature readiness and isolate optional failures (#1142)
- phlo-observatory: run phlo-transform workspaces as Phlo assets (#961)
- phlo-observatory: add lakehouse authoring and operational workflows (#1174)
- phlo-observatory: add v1 package install plan and apply resources (#1232)
- phlo-observatory: use the full-colour gradient phlo mark (#1257)
- phlo-pandera: enforce explicit event-time freshness promises (#1197)
- phlo-pandera: add dataset grain and aggregate reconciliation rules (#1198)
- phlo-polaris: replace legacy UI in Phlo (#1051)
- phlo-postgres: add phase 6 administration and audit (#1047)
- phlo-transform: run phlo-transform workspaces as Phlo assets (#961)
- phlo-transform: add lakehouse authoring and operational workflows (#1174)
- phlo-trino: add phase-3 asset overview endpoints (#1044)
- phlo-trino: add phase 5 query workspace (#1046)
- phlo-trino: finish Observatory cutover and signed staging promotion (#1049)
- phlo-trino: replace legacy UI in Phlo (#1051)
- phlo-trino: provision isolated authenticated query preview (#1138)
- phlo-trino: add lakehouse authoring and operational workflows (#1174)

### Changed
- phlo: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo: reduce core service and evidence complexity (#1056)
- phlo: reduce complexity in small Python functions (#1057)
- phlo: consolidate validation into four check buckets (#1072)
- phlo: reduce provider package complexity (#1079)
- phlo: defer command imports and cache plugin discovery (#1081)
- phlo: test then simplify five poorly covered complexity offenders (#1090)
- phlo: bring release and validation scripts under complexity 15 (#1092)
- phlo: read staged parquet once for all domain quality checks (#1095)
- phlo: type v1 deployment safety assertions (#1098)
- phlo: finish package-owned process settings migration (#1103)
- phlo: validate typed run evidence and provider boundaries (#1105)
- phlo: break core import cycles and enforce layering (#1096)
- phlo: bound validation and index reconciliation (#988) (#1107)
- phlo: split all issue 996 large functions into phases (#1106)
- phlo: parallelise coverage and integration checks (#1147)
- phlo: remove Dataset production compatibility aliases scheduled for 0.19.0 (#1216)
- phlo: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo: deepen core and provider modules (round 1) (#1264)
- phlo: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-api: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo-api: reduce complexity in small Python functions (#1057)
- phlo-api: reduce provider package complexity (#1079)
- phlo-api: test then simplify five poorly covered complexity offenders (#1090)
- phlo-api: type v1 deployment safety assertions (#1098)
- phlo-api: finish package-owned process settings migration (#1103)
- phlo-api: validate typed run evidence and provider boundaries (#1105)
- phlo-api: break core import cycles and enforce layering (#1096)
- phlo-api: split all issue 996 large functions into phases (#1106)
- phlo-api: parallelise coverage and integration checks (#1147)
- phlo-api: remove Dataset production compatibility aliases scheduled for 0.19.0 (#1216)
- phlo-api: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo-api: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo-api: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-api: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-api: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-api: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-api: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-clickhouse: validate typed run evidence and provider boundaries (#1105)
- phlo-core-plugins: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dagster: reduce complexity in small Python functions (#1057)
- phlo-dagster: reduce provider package complexity (#1079)
- phlo-dagster: finish package-owned process settings migration (#1103)
- phlo-dagster: break core import cycles and enforce layering (#1096)
- phlo-dagster: split all issue 996 large functions into phases (#1106)
- phlo-dagster: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dagster: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-dagster: deepen core and provider modules (round 1) (#1264)
- phlo-dagster: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo-dagster: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-dagster: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-dagster: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-dbt: reduce complexity in small Python functions (#1057)
- phlo-dbt: reduce provider package complexity (#1079)
- phlo-dbt: finish package-owned process settings migration (#1103)
- phlo-dbt: break core import cycles and enforce layering (#1096)
- phlo-dbt: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-dbt: deepen core and provider modules (round 1) (#1264)
- phlo-dbt: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-delta: test then simplify five poorly covered complexity offenders (#1090)
- phlo-delta: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: read staged parquet once for all domain quality checks (#1095)
- phlo-dlt: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: break core import cycles and enforce layering (#1096)
- phlo-dlt: bound validation and index reconciliation (#988) (#1107)
- phlo-dlt: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dlt: deepen core and provider modules (round 1) (#1264)
- phlo-dlt: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-dlt: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-dlt: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-iceberg: reduce provider package complexity (#1079)
- phlo-iceberg: test then simplify five poorly covered complexity offenders (#1090)
- phlo-iceberg: break core import cycles and enforce layering (#1096)
- phlo-iceberg: bound validation and index reconciliation (#988) (#1107)
- phlo-iceberg: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-iceberg: deepen core and provider modules (round 1) (#1264)
- phlo-kafka: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-lineage: finish package-owned process settings migration (#1103)
- phlo-lineage: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-mcp: defer command imports and cache plugin discovery (#1081)
- phlo-mcp: finish package-owned process settings migration (#1103)
- phlo-mcp: split all issue 996 large functions into phases (#1106)
- phlo-mcp: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo-minio: parallelise coverage and integration checks (#1147)
- phlo-nessie: reduce provider package complexity (#1079)
- phlo-nessie: test then simplify five poorly covered complexity offenders (#1090)
- phlo-observatory: finish package-owned process settings migration (#1103)
- phlo-observe-plugin: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-openmetadata: reduce provider package complexity (#1079)
- phlo-openmetadata: finish package-owned process settings migration (#1103)
- phlo-openmetadata: break core import cycles and enforce layering (#1096)
- phlo-otel: finish package-owned process settings migration (#1103)
- phlo-otel: parallelise coverage and integration checks (#1147)
- phlo-pandera: reduce complexity in small Python functions (#1057)
- phlo-pandera: test then simplify five poorly covered complexity offenders (#1090)
- phlo-pandera: finish package-owned process settings migration (#1103)
- phlo-pandera: bound validation and index reconciliation (#988) (#1107)
- phlo-pandera: split all issue 996 large functions into phases (#1106)
- phlo-pandera: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-pandera: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-pandera: deepen core and provider modules (round 1) (#1264)
- phlo-pandera: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-pandera: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-pandera: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-polaris: reduce provider package complexity (#1079)
- phlo-polaris: finish package-owned process settings migration (#1103)
- phlo-postgres: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-sling: finish package-owned process settings migration (#1103)
- phlo-sling: validate typed run evidence and provider boundaries (#1105)
- phlo-sling: break core import cycles and enforce layering (#1096)
- phlo-superset: break core import cycles and enforce layering (#1096)
- phlo-transform: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-trino: reduce repeated dbt and Dagster orchestration work (#1255)

### Fixed
- phlo: audit frozen Python locks (#969)
- phlo: enable verified release recovery (#972)
- phlo: retry transient PyPI metadata failures (#973)
- phlo: regenerate support docs in release PRs (#974)
- phlo: keep transformer workspace clean (#975)
- phlo: resolve nightly integration test failures (#978)
- phlo: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo: record actor, reason and time on break-glass deny/revoke (#1026)
- phlo: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo: default Observatory auth on in production-like environments (#1025)
- phlo: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo: redact credentials from logged URLs (#1041)
- phlo: restore release candidate evidence on main (#1043)
- phlo: repair post-merge release checks (#1052)
- phlo: restore schedule and automation host tools (#1054)
- phlo: restore signed review capability lookup (#1060)
- phlo: improve keyboard and screen reader accessibility (#1058)
- phlo: restore clean dependency audits on main (#1063)
- phlo: patch writer sharp vulnerability with scoped override (#1069)
- phlo: restrict image publication to explicit release staging (#1070)
- phlo: reuse authenticated queue validation on main automatically (#1071)
- phlo: publish merge deletes and append atomically (#1073)
- phlo: remove required-reviewer publication gate (#1083)
- phlo: publish images independently of Phlo releases (#1084)
- phlo: define deprecation removal deadlines and count legacy usage (#1082)
- phlo: roll out published images to existing and new lakehouses (#1085)
- phlo: give asset lineage a keyboard-accessible table (#1089)
- phlo: drop unpublished blueprints extra and gate extras on PyPI (#1091)
- phlo: present orchestrator pipelines as jobs (#1099)
- phlo: pin Dockerfile bases and enforce digest updates (#1100)
- phlo: require qualified OIDC publication and signed digests (#1102)
- phlo: share operation controls across replicas (#1108)
- phlo: remove credential defaults and harden runtime access (#1101)
- phlo: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo: apply dependency triage trigger exception inline (#1116)
- phlo: patch MCP and remove host/day qualification gates (#1117)
- phlo: restore merge-triggered publication and repair staging (#1119)
- phlo: make ReleaseX merges publish qualified artifacts (#1121)
- phlo: resolve workflow lint and MCP advisory follow-up (#1136)
- phlo: harden startup and provider reliability (#1140)
- phlo: preserve provider schema and Dagster resource contracts (#1139)
- phlo: bind publication to the selected environment (#1143)
- phlo: patch aiohttp security advisories (#1153)
- phlo: load env files in nightly readiness checks (#1154)
- phlo: close reliability issue evidence gaps (#1156)
- phlo: stabilize upgrade plans and strengthen installed acceptance (#1157)
- phlo: isolate generated credentials and run WAP in its stack (#1158)
- phlo: upgrade certifi to 2026.10.19 (#1166)
- phlo: clear dependency advisories across all consumers (#1172)
- phlo: clear October 2026 advisories in root and observatory locks (#1176)
- phlo: integrate authoring and operational workflows (#1175)
- phlo: select stable releases for container rescans (#1178)
- phlo: publish patched container as 0.17.2 (#1173)
- phlo: refresh vulnerable dependency locks (#1195)
- phlo: resolve source-to-report release dependencies locally (#1201)
- phlo: prevent stale WAP audit approval with candidate-bound checks (#1202)
- phlo: wait for the dependency producer before triage refusal (#1204)
- phlo: publish complete advisory remediation PRs (#1207)
- phlo: upgrade msgpack to 1.2.4 for GHSA-j586-36cw-2gc2 (#1206)
- phlo: upgrade seroval to 1.7.3 for GHSA-9wx9-5pv9 and GHSA-f86p-h4j2 (#1208)
- phlo: advance patched container to immutable 0.17.3 (#1209)
- phlo: verify every first-party image signature before failing the rescan (#1212)
- phlo: wait for the lagging job list before judging full-queue evidence (#1218)
- phlo: journal each exact maintenance plan for the real principal (#1219)
- phlo: bind HTTP maintenance apply to the plan's token and ref (#1220)
- phlo: close SQLite connections in sensors, API and tests (#1225)
- phlo: remove three order- and timing-dependent test flakes (#1234)
- phlo: make the Docker socket path of the socket proxies configurable (#1241)
- phlo: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo: keep client and cookie secrets across regeneration (#1243)
- phlo: log quality-check events through Phlo's structured logger (#1244)
- phlo: install pyiceberg-core for partition transform writes (#1242)
- phlo: skip settings lookups for nested GraphQL fields (#1240)
- phlo: run cron-scheduled assets without starting a sensor by hand (#1239)
- phlo: apply canonical subject role assignments to request principals (#1237)
- phlo: run project-owning containers as container root under rootless Docker (#1245)
- phlo: treat a vanished /proc stat as an exited process (#1248)
- phlo: tag daemon-launched runs with the default environment ref (#1247)
- phlo: make Observatory and API ingress hostnames configurable (#1238)
- phlo: read the job asset inventory through its repository (#1249)
- phlo: patch minimatch and unblock release validation (#1259)
- phlo: apply Debian security updates during image builds (#1263)
- phlo: recover containers after active worker loss (#1262)
- phlo: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo: scan only changed first-party images on pull requests (#1274)
- phlo: handle planning errors and preserve retention diagnostics (#1271)
- phlo: keep pre-submission claim refusals retryable (#1272)
- phlo: make publication and orchestration recovery explicit (#1277)
- phlo: upgrade opentelemetry-api to 1.45.2 for GHSA-mf5v-w3w3-f6cg (#1283)
- phlo: preserve data and reconcile access (#1281)
- phlo: correct plugin and observability lifecycles (#1282)
- phlo: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-airbyte: remove credential defaults and harden runtime access (#1101)
- phlo-alerting: correct plugin and observability lifecycles (#1282)
- phlo-alloy: remove credential defaults and harden runtime access (#1101)
- phlo-alloy: make the Docker socket path of the socket proxies configurable (#1241)
- phlo-api: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-api: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo-api: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo-api: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-api: repair post-merge release checks (#1052)
- phlo-api: roll out published images to existing and new lakehouses (#1085)
- phlo-api: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-api: share operation controls across replicas (#1108)
- phlo-api: remove credential defaults and harden runtime access (#1101)
- phlo-api: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-api: harden startup and provider reliability (#1140)
- phlo-api: bind publication to the selected environment (#1143)
- phlo-api: close reliability issue evidence gaps (#1156)
- phlo-api: integrate authoring and operational workflows (#1175)
- phlo-api: publish patched container as 0.17.2 (#1173)
- phlo-api: advance patched container to immutable 0.17.3 (#1209)
- phlo-api: journal each exact maintenance plan for the real principal (#1219)
- phlo-api: bind HTTP maintenance apply to the plan's token and ref (#1220)
- phlo-api: close SQLite connections in sensors, API and tests (#1225)
- phlo-api: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo-api: apply canonical subject role assignments to request principals (#1237)
- phlo-api: make Observatory and API ingress hostnames configurable (#1238)
- phlo-api: read the job asset inventory through its repository (#1249)
- phlo-api: apply Debian security updates during image builds (#1263)
- phlo-api: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-api: handle planning errors and preserve retention diagnostics (#1271)
- phlo-api: keep pre-submission claim refusals retryable (#1272)
- phlo-api: make publication and orchestration recovery explicit (#1277)
- phlo-api: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-dagster: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-dagster: repair post-merge release checks (#1052)
- phlo-dagster: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-dagster: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-dagster: remove credential defaults and harden runtime access (#1101)
- phlo-dagster: preserve provider schema and Dagster resource contracts (#1139)
- phlo-dagster: bind publication to the selected environment (#1143)
- phlo-dagster: prevent stale WAP audit approval with candidate-bound checks (#1202)
- phlo-dagster: close SQLite connections in sensors, API and tests (#1225)
- phlo-dagster: skip settings lookups for nested GraphQL fields (#1240)
- phlo-dagster: run cron-scheduled assets without starting a sensor by hand (#1239)
- phlo-dagster: run project-owning containers as container root under rootless Docker (#1245)
- phlo-dagster: tag daemon-launched runs with the default environment ref (#1247)
- phlo-dagster: recover containers after active worker loss (#1262)
- phlo-dagster: handle planning errors and preserve retention diagnostics (#1271)
- phlo-dagster: keep pre-submission claim refusals retryable (#1272)
- phlo-dagster: make publication and orchestration recovery explicit (#1277)
- phlo-dagster: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-delta: roll out published images to existing and new lakehouses (#1085)
- phlo-delta: publish patched container as 0.17.2 (#1173)
- phlo-delta: advance patched container to immutable 0.17.3 (#1209)
- phlo-delta: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-delta: preserve data and reconcile access (#1281)
- phlo-dlt: publish merge deletes and append atomically (#1073)
- phlo-dlt: preserve provider schema and Dagster resource contracts (#1139)
- phlo-dlt: integrate authoring and operational workflows (#1175)
- phlo-dlt: remove three order- and timing-dependent test flakes (#1234)
- phlo-grafana: remove credential defaults and harden runtime access (#1101)
- phlo-hasura: remove credential defaults and harden runtime access (#1101)
- phlo-iceberg: restore release candidate evidence on main (#1043)
- phlo-iceberg: publish merge deletes and append atomically (#1073)
- phlo-iceberg: make ReleaseX merges publish qualified artifacts (#1121)
- phlo-iceberg: bind publication to the selected environment (#1143)
- phlo-iceberg: install pyiceberg-core for partition transform writes (#1242)
- phlo-lineage: resolve source-to-report release dependencies locally (#1201)
- phlo-lineage: correct plugin and observability lifecycles (#1282)
- phlo-loki: remove credential defaults and harden runtime access (#1101)
- phlo-mcp: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-mcp: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-mcp: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-mcp: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-mcp: patch MCP and remove host/day qualification gates (#1117)
- phlo-minio: resolve nightly integration test failures (#978)
- phlo-minio: publish images independently of Phlo releases (#1084)
- phlo-minio: roll out published images to existing and new lakehouses (#1085)
- phlo-minio: remove credential defaults and harden runtime access (#1101)
- phlo-minio: publish patched container as 0.17.2 (#1173)
- phlo-minio: publish complete advisory remediation PRs (#1207)
- phlo-minio: advance patched container to immutable 0.17.3 (#1209)
- phlo-minio: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-minio: preserve data and reconcile access (#1281)
- phlo-nessie: remove credential defaults and harden runtime access (#1101)
- phlo-nessie: bind publication to the selected environment (#1143)
- phlo-oauth2-proxy: keep client and cookie secrets across regeneration (#1243)
- phlo-oauth2-proxy: make Observatory and API ingress hostnames configurable (#1238)
- phlo-observatory: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-observatory: default Observatory auth on in production-like environments (#1025)
- phlo-observatory: improve keyboard and screen reader accessibility (#1058)
- phlo-observatory: give asset lineage a keyboard-accessible table (#1089)
- phlo-observatory: present orchestrator pipelines as jobs (#1099)
- phlo-observatory: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-observatory: stabilize upgrade plans and strengthen installed acceptance (#1157)
- phlo-observatory: clear dependency advisories across all consumers (#1172)
- phlo-observatory: clear October 2026 advisories in root and observatory locks (#1176)
- phlo-observatory: integrate authoring and operational workflows (#1175)
- phlo-observatory: upgrade seroval to 1.7.3 for GHSA-9wx9-5pv9 and GHSA-f86p-h4j2 (#1208)
- phlo-observatory: make Observatory and API ingress hostnames configurable (#1238)
- phlo-observatory: patch minimatch and unblock release validation (#1259)
- phlo-observe-plugin: remove credential defaults and harden runtime access (#1101)
- phlo-openmetadata: remove credential defaults and harden runtime access (#1101)
- phlo-pandera: log quality-check events through Phlo's structured logger (#1244)
- phlo-pgweb: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: bind publication to the selected environment (#1143)
- phlo-polaris: make publication and orchestration recovery explicit (#1277)
- phlo-postgres: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-postgres: share operation controls across replicas (#1108)
- phlo-postgres: remove credential defaults and harden runtime access (#1101)
- phlo-postgres: integrate authoring and operational workflows (#1175)
- phlo-postgrest: remove credential defaults and harden runtime access (#1101)
- phlo-postgrest: preserve data and reconcile access (#1281)
- phlo-prometheus: remove credential defaults and harden runtime access (#1101)
- phlo-rustfs: remove credential defaults and harden runtime access (#1101)
- phlo-superset: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: make the Docker socket path of the socket proxies configurable (#1241)
- phlo-traefik: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo-transform: integrate authoring and operational workflows (#1175)
- phlo-trino: remove credential defaults and harden runtime access (#1101)
- phlo-trino: harden startup and provider reliability (#1140)
- phlo-trino: bind publication to the selected environment (#1143)
- phlo-trino: integrate authoring and operational workflows (#1175)
- phlo-trino: make publication and orchestration recovery explicit (#1277)

### Contributors
Thanks to our contributors for this release:
- @iamgp (618 commits)

## [phlo 0.18.0 + 38 packages] - 2026-10-16

### Added
- phlo: add phase-1 v1 identity, environments, services and events (#1040)
- phlo: add durable incident management endpoints (#1042)
- phlo: add phase-3 asset overview endpoints (#1044)
- phlo: add phase 4 jobs and runs API (#1045)
- phlo: add phase 5 query workspace (#1046)
- phlo: add phase 6 administration and audit (#1047)
- phlo: add branch workflows for unified API (#1048)
- phlo: finish Observatory cutover and signed staging promotion (#1049)
- phlo: add OIDC authentication with oauth2-proxy (#1050)
- phlo: replace legacy UI in Phlo (#1051)
- phlo: separate merge, maintenance and immutable release contracts (#1068)
- phlo: publish complete local file export sets (#1074)
- phlo: add shared service-file overrides across providers (#1076)
- phlo: enforce explicit write schema policies (#1075)
- phlo: replay-safe immutable history ingestion (#1077)
- phlo: build Phlo-owned images for GHCR publication (#1080)
- phlo: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo: complete bounded remaining unified client contracts (#1112)
- phlo: align public vocabulary and enforce service topology (#1104)
- phlo-alerting: replace legacy UI in Phlo (#1051)
- phlo-api: add phase-1 v1 identity, environments, services and events (#1040)
- phlo-api: add durable incident management endpoints (#1042)
- phlo-api: add phase-3 asset overview endpoints (#1044)
- phlo-api: add phase 4 jobs and runs API (#1045)
- phlo-api: add phase 5 query workspace (#1046)
- phlo-api: add phase 6 administration and audit (#1047)
- phlo-api: add branch workflows for unified API (#1048)
- phlo-api: finish Observatory cutover and signed staging promotion (#1049)
- phlo-api: add OIDC authentication with oauth2-proxy (#1050)
- phlo-api: replace legacy UI in Phlo (#1051)
- phlo-api: build Phlo-owned images for GHCR publication (#1080)
- phlo-api: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo-api: complete bounded remaining unified client contracts (#1112)
- phlo-api: align public vocabulary and enforce service topology (#1104)
- phlo-dagster: add durable incident management endpoints (#1042)
- phlo-dagster: add phase-3 asset overview endpoints (#1044)
- phlo-dagster: add OIDC authentication with oauth2-proxy (#1050)
- phlo-dagster: replace legacy UI in Phlo (#1051)
- phlo-dagster: add shared service-file overrides across providers (#1076)
- phlo-dbt: replace legacy UI in Phlo (#1051)
- phlo-delta: build Phlo-owned images for GHCR publication (#1080)
- phlo-dlt: replace legacy UI in Phlo (#1051)
- phlo-dlt: enforce explicit write schema policies (#1075)
- phlo-dlt: replay-safe immutable history ingestion (#1077)
- phlo-grafana: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: replace legacy UI in Phlo (#1051)
- phlo-iceberg: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: enforce explicit write schema policies (#1075)
- phlo-iceberg: replay-safe immutable history ingestion (#1077)
- phlo-kafka: enforce explicit write schema policies (#1075)
- phlo-minio: build Phlo-owned images for GHCR publication (#1080)
- phlo-nessie: finish Observatory cutover and signed staging promotion (#1049)
- phlo-nessie: replace legacy UI in Phlo (#1051)
- phlo-oauth2-proxy: add OIDC authentication with oauth2-proxy (#1050)
- phlo-observatory: finish Observatory cutover and signed staging promotion (#1049)
- phlo-observatory: replace legacy UI in Phlo (#1051)
- phlo-observatory: complete bounded remaining unified client contracts (#1112)
- phlo-polaris: replace legacy UI in Phlo (#1051)
- phlo-postgres: add phase 6 administration and audit (#1047)
- phlo-trino: add phase-3 asset overview endpoints (#1044)
- phlo-trino: add phase 5 query workspace (#1046)
- phlo-trino: finish Observatory cutover and signed staging promotion (#1049)
- phlo-trino: replace legacy UI in Phlo (#1051)

### Changed
- phlo: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo: reduce core service and evidence complexity (#1056)
- phlo: reduce complexity in small Python functions (#1057)
- phlo: consolidate validation into four check buckets (#1072)
- phlo: reduce provider package complexity (#1079)
- phlo: defer command imports and cache plugin discovery (#1081)
- phlo: test then simplify five poorly covered complexity offenders (#1090)
- phlo: bring release and validation scripts under complexity 15 (#1092)
- phlo: read staged parquet once for all domain quality checks (#1095)
- phlo: type v1 deployment safety assertions (#1098)
- phlo: finish package-owned process settings migration (#1103)
- phlo: validate typed run evidence and provider boundaries (#1105)
- phlo: break core import cycles and enforce layering (#1096)
- phlo: bound validation and index reconciliation (#988) (#1107)
- phlo: split all issue 996 large functions into phases (#1106)
- phlo-api: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo-api: reduce complexity in small Python functions (#1057)
- phlo-api: reduce provider package complexity (#1079)
- phlo-api: test then simplify five poorly covered complexity offenders (#1090)
- phlo-api: type v1 deployment safety assertions (#1098)
- phlo-api: finish package-owned process settings migration (#1103)
- phlo-api: validate typed run evidence and provider boundaries (#1105)
- phlo-api: break core import cycles and enforce layering (#1096)
- phlo-api: split all issue 996 large functions into phases (#1106)
- phlo-clickhouse: validate typed run evidence and provider boundaries (#1105)
- phlo-dagster: reduce complexity in small Python functions (#1057)
- phlo-dagster: reduce provider package complexity (#1079)
- phlo-dagster: finish package-owned process settings migration (#1103)
- phlo-dagster: break core import cycles and enforce layering (#1096)
- phlo-dagster: split all issue 996 large functions into phases (#1106)
- phlo-dbt: reduce complexity in small Python functions (#1057)
- phlo-dbt: reduce provider package complexity (#1079)
- phlo-dbt: finish package-owned process settings migration (#1103)
- phlo-dbt: break core import cycles and enforce layering (#1096)
- phlo-delta: test then simplify five poorly covered complexity offenders (#1090)
- phlo-delta: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: read staged parquet once for all domain quality checks (#1095)
- phlo-dlt: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: break core import cycles and enforce layering (#1096)
- phlo-dlt: bound validation and index reconciliation (#988) (#1107)
- phlo-iceberg: reduce provider package complexity (#1079)
- phlo-iceberg: test then simplify five poorly covered complexity offenders (#1090)
- phlo-iceberg: break core import cycles and enforce layering (#1096)
- phlo-iceberg: bound validation and index reconciliation (#988) (#1107)
- phlo-lineage: finish package-owned process settings migration (#1103)
- phlo-mcp: defer command imports and cache plugin discovery (#1081)
- phlo-mcp: finish package-owned process settings migration (#1103)
- phlo-mcp: split all issue 996 large functions into phases (#1106)
- phlo-nessie: reduce provider package complexity (#1079)
- phlo-nessie: test then simplify five poorly covered complexity offenders (#1090)
- phlo-observatory: finish package-owned process settings migration (#1103)
- phlo-openmetadata: reduce provider package complexity (#1079)
- phlo-openmetadata: finish package-owned process settings migration (#1103)
- phlo-openmetadata: break core import cycles and enforce layering (#1096)
- phlo-otel: finish package-owned process settings migration (#1103)
- phlo-pandera: reduce complexity in small Python functions (#1057)
- phlo-pandera: test then simplify five poorly covered complexity offenders (#1090)
- phlo-pandera: finish package-owned process settings migration (#1103)
- phlo-pandera: bound validation and index reconciliation (#988) (#1107)
- phlo-pandera: split all issue 996 large functions into phases (#1106)
- phlo-polaris: reduce provider package complexity (#1079)
- phlo-polaris: finish package-owned process settings migration (#1103)
- phlo-sling: finish package-owned process settings migration (#1103)
- phlo-sling: validate typed run evidence and provider boundaries (#1105)
- phlo-sling: break core import cycles and enforce layering (#1096)
- phlo-superset: break core import cycles and enforce layering (#1096)

### Fixed
- phlo: audit frozen Python locks (#969)
- phlo: enable verified release recovery (#972)
- phlo: retry transient PyPI metadata failures (#973)
- phlo: regenerate support docs in release PRs (#974)
- phlo: keep transformer workspace clean (#975)
- phlo: resolve nightly integration test failures (#978)
- phlo: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo: record actor, reason and time on break-glass deny/revoke (#1026)
- phlo: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo: default Observatory auth on in production-like environments (#1025)
- phlo: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo: redact credentials from logged URLs (#1041)
- phlo: restore release candidate evidence on main (#1043)
- phlo: repair post-merge release checks (#1052)
- phlo: restore schedule and automation host tools (#1054)
- phlo: restore signed review capability lookup (#1060)
- phlo: improve keyboard and screen reader accessibility (#1058)
- phlo: restore clean dependency audits on main (#1063)
- phlo: patch writer sharp vulnerability with scoped override (#1069)
- phlo: restrict image publication to explicit release staging (#1070)
- phlo: reuse authenticated queue validation on main automatically (#1071)
- phlo: publish merge deletes and append atomically (#1073)
- phlo: remove required-reviewer publication gate (#1083)
- phlo: publish images independently of Phlo releases (#1084)
- phlo: define deprecation removal deadlines and count legacy usage (#1082)
- phlo: roll out published images to existing and new lakehouses (#1085)
- phlo: give asset lineage a keyboard-accessible table (#1089)
- phlo: drop unpublished blueprints extra and gate extras on PyPI (#1091)
- phlo: present orchestrator pipelines as jobs (#1099)
- phlo: pin Dockerfile bases and enforce digest updates (#1100)
- phlo: require qualified OIDC publication and signed digests (#1102)
- phlo: share operation controls across replicas (#1108)
- phlo: remove credential defaults and harden runtime access (#1101)
- phlo: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo: apply dependency triage trigger exception inline (#1116)
- phlo: patch MCP and remove host/day qualification gates (#1117)
- phlo: restore merge-triggered publication and repair staging (#1119)
- phlo: make ReleaseX merges publish qualified artifacts (#1121)
- phlo-airbyte: remove credential defaults and harden runtime access (#1101)
- phlo-alloy: remove credential defaults and harden runtime access (#1101)
- phlo-api: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-api: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo-api: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo-api: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-api: repair post-merge release checks (#1052)
- phlo-api: roll out published images to existing and new lakehouses (#1085)
- phlo-api: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-api: share operation controls across replicas (#1108)
- phlo-api: remove credential defaults and harden runtime access (#1101)
- phlo-api: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-dagster: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-dagster: repair post-merge release checks (#1052)
- phlo-dagster: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-dagster: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-dagster: remove credential defaults and harden runtime access (#1101)
- phlo-delta: roll out published images to existing and new lakehouses (#1085)
- phlo-dlt: publish merge deletes and append atomically (#1073)
- phlo-grafana: remove credential defaults and harden runtime access (#1101)
- phlo-hasura: remove credential defaults and harden runtime access (#1101)
- phlo-iceberg: restore release candidate evidence on main (#1043)
- phlo-iceberg: publish merge deletes and append atomically (#1073)
- phlo-loki: remove credential defaults and harden runtime access (#1101)
- phlo-mcp: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-mcp: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-mcp: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-mcp: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-mcp: patch MCP and remove host/day qualification gates (#1117)
- phlo-minio: resolve nightly integration test failures (#978)
- phlo-minio: publish images independently of Phlo releases (#1084)
- phlo-minio: roll out published images to existing and new lakehouses (#1085)
- phlo-minio: remove credential defaults and harden runtime access (#1101)
- phlo-nessie: remove credential defaults and harden runtime access (#1101)
- phlo-observatory: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-observatory: default Observatory auth on in production-like environments (#1025)
- phlo-observatory: improve keyboard and screen reader accessibility (#1058)
- phlo-observatory: give asset lineage a keyboard-accessible table (#1089)
- phlo-observatory: present orchestrator pipelines as jobs (#1099)
- phlo-observatory: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-observe-plugin: remove credential defaults and harden runtime access (#1101)
- phlo-openmetadata: remove credential defaults and harden runtime access (#1101)
- phlo-pgweb: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: remove credential defaults and harden runtime access (#1101)
- phlo-postgres: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-postgres: share operation controls across replicas (#1108)
- phlo-postgres: remove credential defaults and harden runtime access (#1101)
- phlo-postgrest: remove credential defaults and harden runtime access (#1101)
- phlo-prometheus: remove credential defaults and harden runtime access (#1101)
- phlo-rustfs: remove credential defaults and harden runtime access (#1101)
- phlo-superset: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: remove credential defaults and harden runtime access (#1101)
- phlo-trino: remove credential defaults and harden runtime access (#1101)

### Contributors
Thanks to our contributors for this release:
- @iamgp (295 commits)

### Added
- phlo: use upstream Prometheus and Trino (#687)
- phlo: cede vendor images upstream (#688)
- phlo: harden container image governance (#689)
- phlo: automate upstream image governance (#690)
- phlo: compare Renovate image candidates (#691)
- phlo: link exact durable run reports from Runs (#700)
- phlo: add offline support status (#703)
- phlo: bulk load publishing readiness (#704)
- phlo: route CLI through neutral provider contracts (#709)
- phlo: add Eve-based Phlo agent (#716)
- phlo: triage newly opened issues (#728)
- phlo: adopt transactional workspace preparation (#732)
- phlo: discover provider project templates (#739)
- phlo: lifecycle-manage paged run evidence (#740)
- phlo: ingestion guardrails and ergonomics from examples suite (#767)
- phlo: auto-connection targets for ClickHouse and Delta (#781)
- phlo: warn-severity check failures never block WAP promotion (#782)
- phlo: ship optional Delta Lake catalog for the dev stack (#783)
- phlo: derive arrow schemas and respect table namespaces (#786)
- phlo: add production lakehouse examples (#763)
- phlo: multi-project dbt federation with namespaced asset keys (#794)
- phlo: cross-provider validation of external asset references (#796)
- phlo: production readiness preflight and secure secret files (#810)
- phlo: scoped workload identities for API/Dagster control plane (#813)
- phlo: enforce distinct provider workload identity references (#814)
- phlo: compose provider-owned backend readiness evidence (#816)
- phlo: single severity/blocking contract (#817)
- phlo: route promotion blocking through the single severity contract (#818)
- phlo: compose deterministic run-evidence profiles (#819)
- phlo: register the blessed provider contributions (#820)
- phlo: expose guarded plan-first maintenance operations (#822)
- phlo: create verified backup sets (#823)
- phlo: restore verified sets to explicit targets (#825)
- phlo: prove supported deployment upgrade (Plan 013) (#826)
- phlo: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo: package the Retail Files blueprint as phlo-retail-files (#851) (#907)
- phlo: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo: guarded continuity action API (#848) (#888)
- phlo: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo: verify pipeline actions against durable evidence (#847) (#897)
- phlo: approved deprecation pass (#860) (#899)
- phlo: artifact-bound candidate mode for the release golden path (#834) (#890)
- phlo: continuity actions with plan-first guarded apply (#849) (#898)
- phlo: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo: gate promotion on repeated ADR-0050 evidence and explicit authorization (#835) (#901)
- phlo: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo: unify human and agent command contracts (#919)
- phlo: share lakehouse configuration with private overrides and secrets (#923)
- phlo: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo: add candidate qualification status report, share golden-path harness (#939)
- phlo: share plan-token-journal contract with scheduled ops (#940)
- phlo: live security + journaled-maintenance evidence lane (#943)
- phlo: human-readable pretty drain over canonical events (#948)
- phlo: route maintenance findings with Jev (#952)
- phlo: move GitHub review automation to orbs (#956)
- phlo: replace Eve and Vercel with Amp automation (#964)
- phlo: build Phlo observability on phlo-observe (#962)
- phlo-airbyte: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-airbyte: build Phlo observability on phlo-observe (#962)
- phlo-alerting: build Phlo observability on phlo-observe (#962)
- phlo-alloy: cede vendor images upstream (#688)
- phlo-alloy: build Phlo observability on phlo-observe (#962)
- phlo-api: link exact durable run reports from Runs (#700)
- phlo-api: bulk load publishing readiness (#704)
- phlo-api: lifecycle-manage paged run evidence (#740)
- phlo-api: scoped workload identities for API/Dagster control plane (#813)
- phlo-api: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo-api: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo-api: guarded continuity action API (#848) (#888)
- phlo-api: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-api: unify human and agent command contracts (#919)
- phlo-api: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-api: build Phlo observability on phlo-observe (#962)
- phlo-clickhouse: harden container image governance (#689)
- phlo-clickhouse: derive arrow schemas and respect table namespaces (#786)
- phlo-clickhouse: build Phlo observability on phlo-observe (#962)
- phlo-clickstack: cede vendor images upstream (#688)
- phlo-clickstack: build Phlo observability on phlo-observe (#962)
- phlo-core-plugins: build Phlo observability on phlo-observe (#962)
- phlo-dagster: harden container image governance (#689)
- phlo-dagster: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dagster: warn-severity check failures never block WAP promotion (#782)
- phlo-dagster: cross-provider validation of external asset references (#796)
- phlo-dagster: scoped workload identities for API/Dagster control plane (#813)
- phlo-dagster: route promotion blocking through the single severity contract (#818)
- phlo-dagster: compose deterministic run-evidence profiles (#819)
- phlo-dagster: register the blessed provider contributions (#820)
- phlo-dagster: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-dagster: unify human and agent command contracts (#919)
- phlo-dagster: share plan-token-journal contract with scheduled ops (#940)
- phlo-dagster: human-readable pretty drain over canonical events (#948)
- phlo-dagster: build Phlo observability on phlo-observe (#962)
- phlo-dbt: discover provider project templates (#739)
- phlo-dbt: multi-project dbt federation with namespaced asset keys (#794)
- phlo-dbt: cross-provider validation of external asset references (#796)
- phlo-dbt: register the blessed provider contributions (#820)
- phlo-dbt: approved deprecation pass (#860) (#899)
- phlo-dbt: build Phlo observability on phlo-observe (#962)
- phlo-delta: build Phlo observability on phlo-observe (#962)
- phlo-dlt: route CLI through neutral provider contracts (#709)
- phlo-dlt: discover provider project templates (#739)
- phlo-dlt: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dlt: warn-severity check failures never block WAP promotion (#782)
- phlo-dlt: register the blessed provider contributions (#820)
- phlo-dlt: approved deprecation pass (#860) (#899)
- phlo-dlt: build Phlo observability on phlo-observe (#962)
- phlo-grafana: cede vendor images upstream (#688)
- phlo-grafana: build Phlo observability on phlo-observe (#962)
- phlo-hasura: harden container image governance (#689)
- phlo-hasura: share lakehouse configuration with private overrides and secrets (#923)
- phlo-hasura: build Phlo observability on phlo-observe (#962)
- phlo-iceberg: register the blessed provider contributions (#820)
- phlo-iceberg: create verified backup sets (#823)
- phlo-iceberg: restore verified sets to explicit targets (#825)
- phlo-iceberg: prove supported deployment upgrade (Plan 013) (#826)
- phlo-iceberg: build Phlo observability on phlo-observe (#962)
- phlo-kafka: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-kafka: build Phlo observability on phlo-observe (#962)
- phlo-lineage: build Phlo observability on phlo-observe (#962)
- phlo-loki: cede vendor images upstream (#688)
- phlo-loki: build Phlo observability on phlo-observe (#962)
- phlo-mcp: discover provider project templates (#739)
- phlo-mcp: build Phlo observability on phlo-observe (#962)
- phlo-minio: cede vendor images upstream (#688)
- phlo-minio: compose provider-owned backend readiness evidence (#816)
- phlo-minio: create verified backup sets (#823)
- phlo-minio: restore verified sets to explicit targets (#825)
- phlo-minio: prove supported deployment upgrade (Plan 013) (#826)
- phlo-minio: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-minio: live security + journaled-maintenance evidence lane (#943)
- phlo-minio: build Phlo observability on phlo-observe (#962)
- phlo-nessie: cede vendor images upstream (#688)
- phlo-nessie: compose provider-owned backend readiness evidence (#816)
- phlo-nessie: register the blessed provider contributions (#820)
- phlo-nessie: create verified backup sets (#823)
- phlo-nessie: restore verified sets to explicit targets (#825)
- phlo-nessie: prove supported deployment upgrade (Plan 013) (#826)
- phlo-nessie: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-nessie: live security + journaled-maintenance evidence lane (#943)
- phlo-nessie: build Phlo observability on phlo-observe (#962)
- phlo-oauth2-proxy: cede vendor images upstream (#688)
- phlo-oauth2-proxy: build Phlo observability on phlo-observe (#962)
- phlo-observatory: link exact durable run reports from Runs (#700)
- phlo-observatory: bulk load publishing readiness (#704)
- phlo-observatory: production readiness preflight and secure secret files (#810)
- phlo-observatory: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo-observatory: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo-observatory: verify pipeline actions against durable evidence (#847) (#897)
- phlo-observatory: continuity actions with plan-first guarded apply (#849) (#898)
- phlo-observatory: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-observatory: share lakehouse configuration with private overrides and secrets (#923)
- phlo-observatory: build Phlo observability on phlo-observe (#962)
- phlo-observatory-example: approved deprecation pass (#860) (#899)
- phlo-observatory-example: build Phlo observability on phlo-observe (#962)
- phlo-observe-plugin: human-readable pretty drain over canonical events (#948)
- phlo-observe-plugin: build Phlo observability on phlo-observe (#962)
- phlo-openmetadata: cede vendor images upstream (#688)
- phlo-openmetadata: build Phlo observability on phlo-observe (#962)
- phlo-otel: build Phlo observability on phlo-observe (#962)
- phlo-pandera: route CLI through neutral provider contracts (#709)
- phlo-pandera: register the blessed provider contributions (#820)
- phlo-pandera: build Phlo observability on phlo-observe (#962)
- phlo-pgweb: cede vendor images upstream (#688)
- phlo-pgweb: build Phlo observability on phlo-observe (#962)
- phlo-polaris: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-polaris: build Phlo observability on phlo-observe (#962)
- phlo-postgres: cede vendor images upstream (#688)
- phlo-postgres: harden container image governance (#689)
- phlo-postgres: compose provider-owned backend readiness evidence (#816)
- phlo-postgres: create verified backup sets (#823)
- phlo-postgres: restore verified sets to explicit targets (#825)
- phlo-postgres: prove supported deployment upgrade (Plan 013) (#826)
- phlo-postgres: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-postgres: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-postgres: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-postgres: live security + journaled-maintenance evidence lane (#943)
- phlo-postgres: build Phlo observability on phlo-observe (#962)
- phlo-postgrest: cede vendor images upstream (#688)
- phlo-postgrest: build Phlo observability on phlo-observe (#962)
- phlo-prometheus: use upstream Prometheus and Trino (#687)
- phlo-prometheus: build Phlo observability on phlo-observe (#962)
- phlo-rustfs: harden container image governance (#689)
- phlo-rustfs: build Phlo observability on phlo-observe (#962)
- phlo-sling: discover provider project templates (#739)
- phlo-sling: auto-connection targets for ClickHouse and Delta (#781)
- phlo-sling: build Phlo observability on phlo-observe (#962)
- phlo-superset: cede vendor images upstream (#688)
- phlo-superset: build Phlo observability on phlo-observe (#962)
- phlo-testing: share lakehouse configuration with private overrides and secrets (#923)
- phlo-testing: build Phlo observability on phlo-observe (#962)
- phlo-traefik: harden container image governance (#689)
- phlo-traefik: build Phlo observability on phlo-observe (#962)
- phlo-trino: use upstream Prometheus and Trino (#687)
- phlo-trino: ship optional Delta Lake catalog for the dev stack (#783)
- phlo-trino: compose provider-owned backend readiness evidence (#816)
- phlo-trino: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-trino: build Phlo observability on phlo-observe (#962)

### Changed
- phlo: extract package install route (#707)
- phlo: Route bounded table previews through QueryEngine (#738)
- phlo: resolve provider connections through a neutral capability seam (#815)
- phlo: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-alloy: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: extract package install route (#707)
- phlo-api: Route bounded table previews through QueryEngine (#738)
- phlo-api: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-clickhouse: resolve provider connections through a neutral capability seam (#815)
- phlo-clickhouse: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-core-plugins: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-dbt: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-delta: resolve provider connections through a neutral capability seam (#815)
- phlo-dlt: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-grafana: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-iceberg: resolve provider connections through a neutral capability seam (#815)
- phlo-iceberg: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-mcp: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-minio: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-nessie: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory-example: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observe-plugin: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-pandera: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-pgweb: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-postgres: resolve provider connections through a neutral capability seam (#815)
- phlo-postgres: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-prometheus: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-rustfs: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-sling: resolve provider connections through a neutral capability seam (#815)
- phlo-sling: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-testing: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: Route bounded table previews through QueryEngine (#738)
- phlo-trino: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: canonical events, observer service, opt-in plugin + review fixes (#947)

### Fixed
- phlo: reject request-controlled Loki upstream URLs (#646)
- phlo: fetch history for generated image change detection (#656)
- phlo: remediate all Python type diagnostics (#665)
- phlo: isolate DLT staging and Dagster materialization (#668)
- phlo: prevent quoted-empty MinIO OIDC configuration (#675)
- phlo: custom image runtime and release artifacts (#676)
- phlo: generated image scan report persistence (#677)
- phlo: scan generated images by architecture (#678)
- phlo: install uv before generated image scans (#679)
- phlo: remove Dagster Cargo build cache (#680)
- phlo: mount release state directories writable (#681)
- phlo: harden custom image release validation (#683)
- phlo: pin fixed xtext dependency (#684)
- phlo: resolve generated image build and scan failures
- phlo: correct xtext module path
- phlo: claim mutation idempotency keys before provider execution (#693)
- phlo: correlate WAP cleanup through logical run tags (#694)
- phlo: make settings durable and fail closed (#695)
- phlo: reconcile v1 support claims with committed evidence (#696)
- phlo: authenticate evidence-pack integrity with HMAC-SHA256 (#697)
- phlo: resolve table relations once per preview (#698)
- phlo: bound Loki regex filtering (#701)
- phlo: serialize audit rotation and mutation outcomes (#705)
- phlo: make durable JSON stores transactional (#706)
- phlo: bound observatory log tail reads (#708)
- phlo: stabilize Dagster runtime bootstrap (#713)
- phlo: isolate Dagster runtime filesystem ownership (#714)
- phlo: align release golden path with WAP policy (#715)
- phlo: enforce provider core compatibility epochs (#712)
- phlo: tighten issue triage comments (#730)
- phlo: unresolved idempotency claim expiry (#733)
- phlo: restore release-blocking dependency gate (#734)
- phlo: make WAP promotion recovery retry-safe (#736)
- phlo: add explicit run-evidence migrations (#737)
- phlo: fail closed on release identity (#742)
- phlo: synchronize provider version constants (#744)
- phlo: derive image test versions from support BOM (#745)
- phlo: sync packaged support manifest (#746)
- phlo: pass wheelhouse to generated image builds (#747)
- phlo: restrict tag trigger to generated releases (#749)
- phlo: compare sdist payloads canonically (#750)
- phlo: recognize ingest dlt workflows (#752)
- phlo: install pinned Alpine C++ compiler (#753)
- phlo: default generated Dagster selectors (#754)
- phlo: add launch run correlation tags (#755)
- phlo: resolve consumer Git dependencies (#756)
- phlo: complete WAP backfill lifecycles (#757)
- phlo: provision WAP query catalogs (#759)
- phlo: emit WAP quality check evidence (#760)
- phlo: preserve build results before docs (#761)
- phlo: terminalize failed Dagster runs (#762)
- phlo: preserve launch hashes across promotion retries (#764)
- phlo: run runtime image on glibc so sling binaries execute (#766)
- phlo: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo: keep WARN-only check failures non-blocking end to end (#785)
- phlo: register PHLO_DELTA with sling's native file type (#784)
- phlo: normalize Dagster severity enums before warn comparison (#787)
- phlo: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo: honor deduplication_method in merge paths (#791)
- phlo: repair main release and image publish pipelines (#792)
- phlo: authorize regulated schema and contract mutations (#797)
- phlo: surface workflow discovery failures (#798)
- phlo: validate domain quality before merge (#799)
- phlo: wait for Compose service readiness (#800)
- phlo: propagate native startup failures (#802)
- phlo: recover interrupted native starts (#803)
- phlo: synchronize the canonical inventory (#806)
- phlo: close PostgreSQL connections on failure (#808)
- phlo: initialize each database independently (#809)
- phlo: fail closed on production HTTP routes (#811)
- phlo: propagate authenticated mutations safely (#812)
- phlo: harden PR-stack review findings #810-#826 (#827)
- phlo: serialize durable claims and secure production Dagster (#828)
- phlo: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo: update blueprint pins with release versions
- phlo: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo: accept successful one-shot setup services during readiness (#917)
- phlo: parse services list JSON envelope (#921)
- phlo: preserve failed publications and correlate run evidence (#920)
- phlo: support Windows and native startup (#922)
- phlo: Remove Compose version probe (#926)
- phlo: Windows import failure in journal_store (cross-platform file lock) (#929)
- phlo: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo: seed repo root on sys.path for spawned journal children (#932)
- phlo: wait for GraphQL HTTP before WAP launches (#933)
- phlo: init render rollback and CI validation for stacked PRs (#937)
- phlo: pull minio images from quay.io after docker hub removal (#941)
- phlo: pre-create the nessie bind-mount source before start (#944)
- phlo: clear Python security audit (#951)
- phlo: parent reviews under automation host (#965)
- phlo: stop pinning distro packages in service images (#966)
- phlo: keep generated versions consistent (#967)
- phlo-airbyte: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-alerting: remediate all Python type diagnostics (#665)
- phlo-alerting: enforce provider core compatibility epochs (#712)
- phlo-alerting: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-alloy: harden custom image release validation (#683)
- phlo-alloy: resolve generated image build and scan failures
- phlo-alloy: enforce provider core compatibility epochs (#712)
- phlo-alloy: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-api: reject request-controlled Loki upstream URLs (#646)
- phlo-api: remediate all Python type diagnostics (#665)
- phlo-api: custom image runtime and release artifacts (#676)
- phlo-api: mount release state directories writable (#681)
- phlo-api: harden custom image release validation (#683)
- phlo-api: claim mutation idempotency keys before provider execution (#693)
- phlo-api: make settings durable and fail closed (#695)
- phlo-api: resolve table relations once per preview (#698)
- phlo-api: bound Loki regex filtering (#701)
- phlo-api: serialize audit rotation and mutation outcomes (#705)
- phlo-api: make durable JSON stores transactional (#706)
- phlo-api: bound observatory log tail reads (#708)
- phlo-api: enforce provider core compatibility epochs (#712)
- phlo-api: unresolved idempotency claim expiry (#733)
- phlo-api: resolve consumer Git dependencies (#756)
- phlo-api: terminalize failed Dagster runs (#762)
- phlo-api: repair main release and image publish pipelines (#792)
- phlo-api: synchronize the canonical inventory (#806)
- phlo-api: fail closed on production HTTP routes (#811)
- phlo-api: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-api: clear Python security audit (#951)
- phlo-api: stop pinning distro packages in service images (#966)
- phlo-clickhouse: remediate all Python type diagnostics (#665)
- phlo-clickhouse: enforce provider core compatibility epochs (#712)
- phlo-clickhouse: synchronize provider version constants (#744)
- phlo-clickhouse: honor deduplication_method in merge paths (#791)
- phlo-clickhouse: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-clickstack: remediate all Python type diagnostics (#665)
- phlo-clickstack: enforce provider core compatibility epochs (#712)
- phlo-clickstack: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-core-plugins: remediate all Python type diagnostics (#665)
- phlo-core-plugins: enforce provider core compatibility epochs (#712)
- phlo-core-plugins: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dagster: remediate all Python type diagnostics (#665)
- phlo-dagster: isolate DLT staging and Dagster materialization (#668)
- phlo-dagster: custom image runtime and release artifacts (#676)
- phlo-dagster: remove Dagster Cargo build cache (#680)
- phlo-dagster: harden custom image release validation (#683)
- phlo-dagster: correlate WAP cleanup through logical run tags (#694)
- phlo-dagster: stabilize Dagster runtime bootstrap (#713)
- phlo-dagster: isolate Dagster runtime filesystem ownership (#714)
- phlo-dagster: enforce provider core compatibility epochs (#712)
- phlo-dagster: make WAP promotion recovery retry-safe (#736)
- phlo-dagster: add explicit run-evidence migrations (#737)
- phlo-dagster: install pinned Alpine C++ compiler (#753)
- phlo-dagster: default generated Dagster selectors (#754)
- phlo-dagster: add launch run correlation tags (#755)
- phlo-dagster: resolve consumer Git dependencies (#756)
- phlo-dagster: complete WAP backfill lifecycles (#757)
- phlo-dagster: terminalize failed Dagster runs (#762)
- phlo-dagster: preserve launch hashes across promotion retries (#764)
- phlo-dagster: run runtime image on glibc so sling binaries execute (#766)
- phlo-dagster: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-dagster: keep WARN-only check failures non-blocking end to end (#785)
- phlo-dagster: normalize Dagster severity enums before warn comparison (#787)
- phlo-dagster: repair main release and image publish pipelines (#792)
- phlo-dagster: surface workflow discovery failures (#798)
- phlo-dagster: harden PR-stack review findings #810-#826 (#827)
- phlo-dagster: serialize durable claims and secure production Dagster (#828)
- phlo-dagster: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo-dagster: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dagster: preserve failed publications and correlate run evidence (#920)
- phlo-dagster: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo-dagster: wait for GraphQL HTTP before WAP launches (#933)
- phlo-dagster: pull minio images from quay.io after docker hub removal (#941)
- phlo-dagster: stop pinning distro packages in service images (#966)
- phlo-dbt: remediate all Python type diagnostics (#665)
- phlo-dbt: enforce provider core compatibility epochs (#712)
- phlo-dbt: provision WAP query catalogs (#759)
- phlo-dbt: emit WAP quality check evidence (#760)
- phlo-dbt: preserve build results before docs (#761)
- phlo-dbt: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo-dbt: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo-dbt: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-delta: enforce provider core compatibility epochs (#712)
- phlo-delta: honor deduplication_method in merge paths (#791)
- phlo-delta: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-delta: pull minio images from quay.io after docker hub removal (#941)
- phlo-dlt: remediate all Python type diagnostics (#665)
- phlo-dlt: isolate DLT staging and Dagster materialization (#668)
- phlo-dlt: enforce provider core compatibility epochs (#712)
- phlo-dlt: honor deduplication_method in merge paths (#791)
- phlo-dlt: validate domain quality before merge (#799)
- phlo-dlt: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dlt: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: support Windows and native startup (#922)
- phlo-grafana: enforce provider core compatibility epochs (#712)
- phlo-grafana: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-hasura: remediate all Python type diagnostics (#665)
- phlo-hasura: enforce provider core compatibility epochs (#712)
- phlo-hasura: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-iceberg: remediate all Python type diagnostics (#665)
- phlo-iceberg: enforce provider core compatibility epochs (#712)
- phlo-iceberg: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-iceberg: honor deduplication_method in merge paths (#791)
- phlo-iceberg: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-kafka: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-lineage: remediate all Python type diagnostics (#665)
- phlo-lineage: enforce provider core compatibility epochs (#712)
- phlo-lineage: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-loki: harden custom image release validation (#683)
- phlo-loki: resolve generated image build and scan failures
- phlo-loki: enforce provider core compatibility epochs (#712)
- phlo-loki: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-mcp: remediate all Python type diagnostics (#665)
- phlo-mcp: enforce provider core compatibility epochs (#712)
- phlo-mcp: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-minio: remediate all Python type diagnostics (#665)
- phlo-minio: enforce provider core compatibility epochs (#712)
- phlo-minio: synchronize provider version constants (#744)
- phlo-minio: authorize regulated schema and contract mutations (#797)
- phlo-minio: harden PR-stack review findings #810-#826 (#827)
- phlo-minio: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-nessie: remediate all Python type diagnostics (#665)
- phlo-nessie: enforce provider core compatibility epochs (#712)
- phlo-nessie: synchronize provider version constants (#744)
- phlo-nessie: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-nessie: preserve failed publications and correlate run evidence (#920)
- phlo-oauth2-proxy: harden custom image release validation (#683)
- phlo-oauth2-proxy: pin fixed xtext dependency (#684)
- phlo-oauth2-proxy: correct xtext module path
- phlo-oauth2-proxy: enforce provider core compatibility epochs (#712)
- phlo-oauth2-proxy: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-observatory: isolate DLT staging and Dagster materialization (#668)
- phlo-observatory: make settings durable and fail closed (#695)
- phlo-observatory: reconcile v1 support claims with committed evidence (#696)
- phlo-observatory: enforce provider core compatibility epochs (#712)
- phlo-observatory: restore release-blocking dependency gate (#734)
- phlo-observatory: repair main release and image publish pipelines (#792)
- phlo-observatory: propagate authenticated mutations safely (#812)
- phlo-observatory: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-observatory: stop pinning distro packages in service images (#966)
- phlo-observatory-example: enforce provider core compatibility epochs (#712)
- phlo-observatory-example: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-openmetadata: remediate all Python type diagnostics (#665)
- phlo-openmetadata: enforce provider core compatibility epochs (#712)
- phlo-openmetadata: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-otel: enforce provider core compatibility epochs (#712)
- phlo-otel: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-pandera: remediate all Python type diagnostics (#665)
- phlo-pandera: enforce provider core compatibility epochs (#712)
- phlo-pandera: synchronize provider version constants (#744)
- phlo-pandera: recognize ingest dlt workflows (#752)
- phlo-pandera: authorize regulated schema and contract mutations (#797)
- phlo-pandera: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-pgweb: enforce provider core compatibility epochs (#712)
- phlo-pgweb: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-polaris: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-postgres: remediate all Python type diagnostics (#665)
- phlo-postgres: make settings durable and fail closed (#695)
- phlo-postgres: make durable JSON stores transactional (#706)
- phlo-postgres: enforce provider core compatibility epochs (#712)
- phlo-postgres: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-postgrest: harden custom image release validation (#683)
- phlo-postgrest: enforce provider core compatibility epochs (#712)
- phlo-postgrest: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-prometheus: enforce provider core compatibility epochs (#712)
- phlo-prometheus: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-rustfs: enforce provider core compatibility epochs (#712)
- phlo-rustfs: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-sling: remediate all Python type diagnostics (#665)
- phlo-sling: enforce provider core compatibility epochs (#712)
- phlo-sling: register PHLO_DELTA with sling's native file type (#784)
- phlo-sling: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo-sling: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-superset: enforce provider core compatibility epochs (#712)
- phlo-superset: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-testing: remediate all Python type diagnostics (#665)
- phlo-testing: enforce provider core compatibility epochs (#712)
- phlo-testing: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-traefik: enforce provider core compatibility epochs (#712)
- phlo-traefik: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-trino: remediate all Python type diagnostics (#665)
- phlo-trino: enforce provider core compatibility epochs (#712)
- phlo-trino: prepare fresh workspace identities for release 0.15.1 (#914)

### Contributors
Thanks to our contributors for this release:
- @iamgp (830 commits)

## [phlo 0.16.2 + 37 packages] - 2026-09-09

### Fixed
- phlo: Windows import failure in journal_store (cross-platform file lock) (#929)
- phlo: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo: seed repo root on sys.path for spawned journal children (#932)
- phlo: wait for GraphQL HTTP before WAP launches (#933)
- phlo: init render rollback and CI validation for stacked PRs (#937)
- phlo-dagster: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo-dagster: wait for GraphQL HTTP before WAP launches (#933)

### Contributors
Thanks to our contributors for this release:
- @iamgp (7 commits)

## [phlo 0.16.1 + 37 packages] - 2026-09-09

### Fixed
- phlo: Remove Compose version probe (#926)

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.16.0 + 37 packages] - 2026-09-09

### Added
- phlo: unify human and agent command contracts (#919)
- phlo: share lakehouse configuration with private overrides and secrets (#923)
- phlo-api: unify human and agent command contracts (#919)
- phlo-dagster: unify human and agent command contracts (#919)
- phlo-hasura: share lakehouse configuration with private overrides and secrets (#923)
- phlo-observatory: share lakehouse configuration with private overrides and secrets (#923)
- phlo-testing: share lakehouse configuration with private overrides and secrets (#923)

### Fixed
- phlo: accept successful one-shot setup services during readiness (#917)
- phlo: parse services list JSON envelope (#921)
- phlo: preserve failed publications and correlate run evidence (#920)
- phlo: support Windows and native startup (#922)
- phlo-dagster: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: support Windows and native startup (#922)
- phlo-nessie: preserve failed publications and correlate run evidence (#920)

### Contributors
Thanks to our contributors for this release:
- @iamgp (15 commits)

### Fixed

- Advance every published workspace package to a fresh version after the 0.15.0 publication preflight rejected reused 0.14.0 identities.
- Enable dependency-driven release bumps and reject reused workspace versions before merging a release.
- Preserve the existing PyPI artifact hash checks and the v0.15.0 tag.

# Changelog

## [phlo 0.15.0 + 18 packages] - 2026-09-06

### Added
- phlo: ingestion guardrails and ergonomics from examples suite (#767)
- phlo: auto-connection targets for ClickHouse and Delta (#781)
- phlo: warn-severity check failures never block WAP promotion (#782)
- phlo: ship optional Delta Lake catalog for the dev stack (#783)
- phlo: derive arrow schemas and respect table namespaces (#786)
- phlo: add production lakehouse examples (#763)
- phlo: multi-project dbt federation with namespaced asset keys (#794)
- phlo: cross-provider validation of external asset references (#796)
- phlo: production readiness preflight and secure secret files (#810)
- phlo: scoped workload identities for API/Dagster control plane (#813)
- phlo: enforce distinct provider workload identity references (#814)
- phlo: compose provider-owned backend readiness evidence (#816)
- phlo: single severity/blocking contract (#817)
- phlo: route promotion blocking through the single severity contract (#818)
- phlo: compose deterministic run-evidence profiles (#819)
- phlo: register the blessed provider contributions (#820)
- phlo: expose guarded plan-first maintenance operations (#822)
- phlo: create verified backup sets (#823)
- phlo: restore verified sets to explicit targets (#825)
- phlo: prove supported deployment upgrade (Plan 013) (#826)
- phlo: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo: package the Retail Files blueprint as phlo-retail-files (#851) (#907)
- phlo: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo: guarded continuity action API (#848) (#888)
- phlo: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo: verify pipeline actions against durable evidence (#847) (#897)
- phlo: approved deprecation pass (#860) (#899)
- phlo: artifact-bound candidate mode for the release golden path (#834) (#890)
- phlo: continuity actions with plan-first guarded apply (#849) (#898)
- phlo: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo: gate promotion on repeated ADR-0050 evidence and explicit authorization (#835) (#901)
- phlo: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-airbyte: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-api: scoped workload identities for API/Dagster control plane (#813)
- phlo-api: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo-api: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo-api: guarded continuity action API (#848) (#888)
- phlo-api: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-clickhouse: derive arrow schemas and respect table namespaces (#786)
- phlo-dagster: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dagster: warn-severity check failures never block WAP promotion (#782)
- phlo-dagster: cross-provider validation of external asset references (#796)
- phlo-dagster: scoped workload identities for API/Dagster control plane (#813)
- phlo-dagster: route promotion blocking through the single severity contract (#818)
- phlo-dagster: compose deterministic run-evidence profiles (#819)
- phlo-dagster: register the blessed provider contributions (#820)
- phlo-dagster: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-dbt: multi-project dbt federation with namespaced asset keys (#794)
- phlo-dbt: cross-provider validation of external asset references (#796)
- phlo-dbt: register the blessed provider contributions (#820)
- phlo-dbt: approved deprecation pass (#860) (#899)
- phlo-dlt: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dlt: warn-severity check failures never block WAP promotion (#782)
- phlo-dlt: register the blessed provider contributions (#820)
- phlo-dlt: approved deprecation pass (#860) (#899)
- phlo-iceberg: register the blessed provider contributions (#820)
- phlo-iceberg: create verified backup sets (#823)
- phlo-iceberg: restore verified sets to explicit targets (#825)
- phlo-iceberg: prove supported deployment upgrade (Plan 013) (#826)
- phlo-kafka: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-minio: compose provider-owned backend readiness evidence (#816)
- phlo-minio: create verified backup sets (#823)
- phlo-minio: restore verified sets to explicit targets (#825)
- phlo-minio: prove supported deployment upgrade (Plan 013) (#826)
- phlo-nessie: compose provider-owned backend readiness evidence (#816)
- phlo-nessie: register the blessed provider contributions (#820)
- phlo-nessie: create verified backup sets (#823)
- phlo-nessie: restore verified sets to explicit targets (#825)
- phlo-nessie: prove supported deployment upgrade (Plan 013) (#826)
- phlo-observatory: production readiness preflight and secure secret files (#810)
- phlo-observatory: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo-observatory: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo-observatory: verify pipeline actions against durable evidence (#847) (#897)
- phlo-observatory: continuity actions with plan-first guarded apply (#849) (#898)
- phlo-observatory: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-observatory-example: approved deprecation pass (#860) (#899)
- phlo-pandera: register the blessed provider contributions (#820)
- phlo-polaris: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-postgres: compose provider-owned backend readiness evidence (#816)
- phlo-postgres: create verified backup sets (#823)
- phlo-postgres: restore verified sets to explicit targets (#825)
- phlo-postgres: prove supported deployment upgrade (Plan 013) (#826)
- phlo-postgres: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-postgres: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-sling: auto-connection targets for ClickHouse and Delta (#781)
- phlo-trino: ship optional Delta Lake catalog for the dev stack (#783)
- phlo-trino: compose provider-owned backend readiness evidence (#816)

### Changed
- phlo: resolve provider connections through a neutral capability seam (#815)
- phlo: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-clickhouse: resolve provider connections through a neutral capability seam (#815)
- phlo-clickhouse: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-delta: resolve provider connections through a neutral capability seam (#815)
- phlo-iceberg: resolve provider connections through a neutral capability seam (#815)
- phlo-minio: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-nessie: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory-example: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-pandera: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-postgres: resolve provider connections through a neutral capability seam (#815)
- phlo-postgres: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-sling: resolve provider connections through a neutral capability seam (#815)
- phlo-sling: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)

### Fixed
- phlo: pass wheelhouse to generated image builds (#747)
- phlo: restrict tag trigger to generated releases (#749)
- phlo: compare sdist payloads canonically (#750)
- phlo: recognize ingest dlt workflows (#752)
- phlo: install pinned Alpine C++ compiler (#753)
- phlo: default generated Dagster selectors (#754)
- phlo: add launch run correlation tags (#755)
- phlo: resolve consumer Git dependencies (#756)
- phlo: complete WAP backfill lifecycles (#757)
- phlo: provision WAP query catalogs (#759)
- phlo: emit WAP quality check evidence (#760)
- phlo: preserve build results before docs (#761)
- phlo: terminalize failed Dagster runs (#762)
- phlo: preserve launch hashes across promotion retries (#764)
- phlo: run runtime image on glibc so sling binaries execute (#766)
- phlo: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo: keep WARN-only check failures non-blocking end to end (#785)
- phlo: register PHLO_DELTA with sling's native file type (#784)
- phlo: normalize Dagster severity enums before warn comparison (#787)
- phlo: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo: honor deduplication_method in merge paths (#791)
- phlo: repair main release and image publish pipelines (#792)
- phlo: authorize regulated schema and contract mutations (#797)
- phlo: surface workflow discovery failures (#798)
- phlo: validate domain quality before merge (#799)
- phlo: wait for Compose service readiness (#800)
- phlo: propagate native startup failures (#802)
- phlo: recover interrupted native starts (#803)
- phlo: synchronize the canonical inventory (#806)
- phlo: close PostgreSQL connections on failure (#808)
- phlo: initialize each database independently (#809)
- phlo: fail closed on production HTTP routes (#811)
- phlo: propagate authenticated mutations safely (#812)
- phlo: harden PR-stack review findings #810-#826 (#827)
- phlo: serialize durable claims and secure production Dagster (#828)
- phlo: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo: update blueprint pins with release versions
- phlo-api: resolve consumer Git dependencies (#756)
- phlo-api: terminalize failed Dagster runs (#762)
- phlo-api: repair main release and image publish pipelines (#792)
- phlo-api: synchronize the canonical inventory (#806)
- phlo-api: fail closed on production HTTP routes (#811)
- phlo-clickhouse: honor deduplication_method in merge paths (#791)
- phlo-dagster: install pinned Alpine C++ compiler (#753)
- phlo-dagster: default generated Dagster selectors (#754)
- phlo-dagster: add launch run correlation tags (#755)
- phlo-dagster: resolve consumer Git dependencies (#756)
- phlo-dagster: complete WAP backfill lifecycles (#757)
- phlo-dagster: terminalize failed Dagster runs (#762)
- phlo-dagster: preserve launch hashes across promotion retries (#764)
- phlo-dagster: run runtime image on glibc so sling binaries execute (#766)
- phlo-dagster: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-dagster: keep WARN-only check failures non-blocking end to end (#785)
- phlo-dagster: normalize Dagster severity enums before warn comparison (#787)
- phlo-dagster: repair main release and image publish pipelines (#792)
- phlo-dagster: surface workflow discovery failures (#798)
- phlo-dagster: harden PR-stack review findings #810-#826 (#827)
- phlo-dagster: serialize durable claims and secure production Dagster (#828)
- phlo-dagster: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo-dbt: provision WAP query catalogs (#759)
- phlo-dbt: emit WAP quality check evidence (#760)
- phlo-dbt: preserve build results before docs (#761)
- phlo-dbt: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo-dbt: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo-delta: honor deduplication_method in merge paths (#791)
- phlo-dlt: honor deduplication_method in merge paths (#791)
- phlo-dlt: validate domain quality before merge (#799)
- phlo-iceberg: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-iceberg: honor deduplication_method in merge paths (#791)
- phlo-minio: authorize regulated schema and contract mutations (#797)
- phlo-minio: harden PR-stack review findings #810-#826 (#827)
- phlo-observatory: repair main release and image publish pipelines (#792)
- phlo-observatory: propagate authenticated mutations safely (#812)
- phlo-pandera: recognize ingest dlt workflows (#752)
- phlo-pandera: authorize regulated schema and contract mutations (#797)
- phlo-sling: register PHLO_DELTA with sling's native file type (#784)
- phlo-sling: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)

### Contributors
Thanks to our contributors for this release:
- @iamgp (233 commits)

## [Unreleased]

### Deprecated
- phlo: deprecate the `phlo_quality` third name for the quality decorator (#837 SP9-DECISION-04): calling through `phlo.quality.phlo_quality` / `phlo.phlo_quality` now emits a `DeprecationWarning` while delegating unchanged to the blessed Pandera decorator; use `phlo.quality.pandera` and migrate with `phlo migrate decorators-2026-05` (#860)
- phlo: deprecate the operations adapter quartet (#837 row 10 / S-10): instantiating `SyncToAsyncIngesterAdapter`, `AsyncToSyncIngesterAdapter`, `SyncToAsyncTransformerAdapter`, or `AsyncToSyncTransformerAdapter` now emits a `DeprecationWarning`; implement the target contract directly — no shim will be provided, removal after the deprecation cycle (#860)
- phlo: deprecate the legacy `transformation` plugin SDK family (#837 SP9-DECISION-01, row 7): subclassing `TransformationPlugin` now emits a `DeprecationWarning`; build asset-provider plugins for new integrations. The family stays discoverable, scaffoldable, and importable as community tier (`legacy_verified`) (#860)
- phlo: deprecate the dormant flow/transform authoring decorators (#837 rows 1–4): `@phlo.backfill` (B-30), `@phlo.schedule` (B-31), and `@phlo.transform.sql` (B-34) now emit a `DeprecationWarning` at decoration time and will be removed in an upcoming release; the execution implication taught for `@phlo.publish`/`@phlo.observe`/`@phlo.contract`/`@phlo.access` is deprecated — the governance-metadata path stays supported, and orchestration requires explicit asset/provider definitions (#860)
- phlo: deprecate the `phlo.ingestion` compatibility alias (B-37, #837 row 6): calls through `phlo.ingestion(...)`, `phlo.phlo_ingestion(...)`, and `phlo.ingestion.get_ingestion_assets()` now emit a `DeprecationWarning`; migrate with `phlo migrate decorators-2026-05` (#860)

## [phlo 0.14.0 + 34 packages] - 2026-08-21

### Added
- phlo: use upstream Prometheus and Trino (#687)
- phlo: cede vendor images upstream (#688)
- phlo: harden container image governance (#689)
- phlo: automate upstream image governance (#690)
- phlo: compare Renovate image candidates (#691)
- phlo: link exact durable run reports from Runs (#700)
- phlo: add offline support status (#703)
- phlo: bulk load publishing readiness (#704)
- phlo: route CLI through neutral provider contracts (#709)
- phlo: add Eve-based Phlo agent (#716)
- phlo: triage newly opened issues (#728)
- phlo: adopt transactional workspace preparation (#732)
- phlo: discover provider project templates (#739)
- phlo: lifecycle-manage paged run evidence (#740)
- phlo-alloy: cede vendor images upstream (#688)
- phlo-api: link exact durable run reports from Runs (#700)
- phlo-api: bulk load publishing readiness (#704)
- phlo-api: lifecycle-manage paged run evidence (#740)
- phlo-clickhouse: harden container image governance (#689)
- phlo-clickstack: cede vendor images upstream (#688)
- phlo-dagster: harden container image governance (#689)
- phlo-dbt: discover provider project templates (#739)
- phlo-dlt: route CLI through neutral provider contracts (#709)
- phlo-dlt: discover provider project templates (#739)
- phlo-grafana: cede vendor images upstream (#688)
- phlo-hasura: harden container image governance (#689)
- phlo-loki: cede vendor images upstream (#688)
- phlo-mcp: discover provider project templates (#739)
- phlo-minio: cede vendor images upstream (#688)
- phlo-nessie: cede vendor images upstream (#688)
- phlo-oauth2-proxy: cede vendor images upstream (#688)
- phlo-observatory: link exact durable run reports from Runs (#700)
- phlo-observatory: bulk load publishing readiness (#704)
- phlo-openmetadata: cede vendor images upstream (#688)
- phlo-pandera: route CLI through neutral provider contracts (#709)
- phlo-pgweb: cede vendor images upstream (#688)
- phlo-postgres: cede vendor images upstream (#688)
- phlo-postgres: harden container image governance (#689)
- phlo-postgrest: cede vendor images upstream (#688)
- phlo-prometheus: use upstream Prometheus and Trino (#687)
- phlo-rustfs: harden container image governance (#689)
- phlo-sling: discover provider project templates (#739)
- phlo-superset: cede vendor images upstream (#688)
- phlo-traefik: harden container image governance (#689)
- phlo-trino: use upstream Prometheus and Trino (#687)

### Changed
- phlo: extract package install route (#707)
- phlo: Route bounded table previews through QueryEngine (#738)
- phlo-api: extract package install route (#707)
- phlo-api: Route bounded table previews through QueryEngine (#738)
- phlo-trino: Route bounded table previews through QueryEngine (#738)

### Fixed
- phlo: reject request-controlled Loki upstream URLs (#646)
- phlo: fetch history for generated image change detection (#656)
- phlo: remediate all Python type diagnostics (#665)
- phlo: isolate DLT staging and Dagster materialization (#668)
- phlo: prevent quoted-empty MinIO OIDC configuration (#675)
- phlo: custom image runtime and release artifacts (#676)
- phlo: generated image scan report persistence (#677)
- phlo: scan generated images by architecture (#678)
- phlo: install uv before generated image scans (#679)
- phlo: remove Dagster Cargo build cache (#680)
- phlo: mount release state directories writable (#681)
- phlo: harden custom image release validation (#683)
- phlo: pin fixed xtext dependency (#684)
- phlo: resolve generated image build and scan failures
- phlo: correct xtext module path
- phlo: claim mutation idempotency keys before provider execution (#693)
- phlo: correlate WAP cleanup through logical run tags (#694)
- phlo: make settings durable and fail closed (#695)
- phlo: reconcile v1 support claims with committed evidence (#696)
- phlo: authenticate evidence-pack integrity with HMAC-SHA256 (#697)
- phlo: resolve table relations once per preview (#698)
- phlo: bound Loki regex filtering (#701)
- phlo: serialize audit rotation and mutation outcomes (#705)
- phlo: make durable JSON stores transactional (#706)
- phlo: bound observatory log tail reads (#708)
- phlo: stabilize Dagster runtime bootstrap (#713)
- phlo: isolate Dagster runtime filesystem ownership (#714)
- phlo: align release golden path with WAP policy (#715)
- phlo: enforce provider core compatibility epochs (#712)
- phlo: tighten issue triage comments (#730)
- phlo: unresolved idempotency claim expiry (#733)
- phlo: restore release-blocking dependency gate (#734)
- phlo: make WAP promotion recovery retry-safe (#736)
- phlo: add explicit run-evidence migrations (#737)
- phlo: fail closed on release identity (#742)
- phlo: synchronize provider version constants (#744)
- phlo: derive image test versions from support BOM (#745)
- phlo: sync packaged support manifest (#746)
- phlo-alerting: remediate all Python type diagnostics (#665)
- phlo-alerting: enforce provider core compatibility epochs (#712)
- phlo-alloy: harden custom image release validation (#683)
- phlo-alloy: resolve generated image build and scan failures
- phlo-alloy: enforce provider core compatibility epochs (#712)
- phlo-api: reject request-controlled Loki upstream URLs (#646)
- phlo-api: remediate all Python type diagnostics (#665)
- phlo-api: custom image runtime and release artifacts (#676)
- phlo-api: mount release state directories writable (#681)
- phlo-api: harden custom image release validation (#683)
- phlo-api: claim mutation idempotency keys before provider execution (#693)
- phlo-api: make settings durable and fail closed (#695)
- phlo-api: resolve table relations once per preview (#698)
- phlo-api: bound Loki regex filtering (#701)
- phlo-api: serialize audit rotation and mutation outcomes (#705)
- phlo-api: make durable JSON stores transactional (#706)
- phlo-api: bound observatory log tail reads (#708)
- phlo-api: enforce provider core compatibility epochs (#712)
- phlo-api: unresolved idempotency claim expiry (#733)
- phlo-clickhouse: remediate all Python type diagnostics (#665)
- phlo-clickhouse: enforce provider core compatibility epochs (#712)
- phlo-clickhouse: synchronize provider version constants (#744)
- phlo-clickstack: remediate all Python type diagnostics (#665)
- phlo-clickstack: enforce provider core compatibility epochs (#712)
- phlo-core-plugins: remediate all Python type diagnostics (#665)
- phlo-core-plugins: enforce provider core compatibility epochs (#712)
- phlo-dagster: remediate all Python type diagnostics (#665)
- phlo-dagster: isolate DLT staging and Dagster materialization (#668)
- phlo-dagster: custom image runtime and release artifacts (#676)
- phlo-dagster: remove Dagster Cargo build cache (#680)
- phlo-dagster: harden custom image release validation (#683)
- phlo-dagster: correlate WAP cleanup through logical run tags (#694)
- phlo-dagster: stabilize Dagster runtime bootstrap (#713)
- phlo-dagster: isolate Dagster runtime filesystem ownership (#714)
- phlo-dagster: enforce provider core compatibility epochs (#712)
- phlo-dagster: make WAP promotion recovery retry-safe (#736)
- phlo-dagster: add explicit run-evidence migrations (#737)
- phlo-dbt: remediate all Python type diagnostics (#665)
- phlo-dbt: enforce provider core compatibility epochs (#712)
- phlo-delta: enforce provider core compatibility epochs (#712)
- phlo-dlt: remediate all Python type diagnostics (#665)
- phlo-dlt: isolate DLT staging and Dagster materialization (#668)
- phlo-dlt: enforce provider core compatibility epochs (#712)
- phlo-grafana: enforce provider core compatibility epochs (#712)
- phlo-hasura: remediate all Python type diagnostics (#665)
- phlo-hasura: enforce provider core compatibility epochs (#712)
- phlo-iceberg: remediate all Python type diagnostics (#665)
- phlo-iceberg: enforce provider core compatibility epochs (#712)
- phlo-lineage: remediate all Python type diagnostics (#665)
- phlo-lineage: enforce provider core compatibility epochs (#712)
- phlo-loki: harden custom image release validation (#683)
- phlo-loki: resolve generated image build and scan failures
- phlo-loki: enforce provider core compatibility epochs (#712)
- phlo-mcp: remediate all Python type diagnostics (#665)
- phlo-mcp: enforce provider core compatibility epochs (#712)
- phlo-minio: remediate all Python type diagnostics (#665)
- phlo-minio: enforce provider core compatibility epochs (#712)
- phlo-minio: synchronize provider version constants (#744)
- phlo-nessie: remediate all Python type diagnostics (#665)
- phlo-nessie: enforce provider core compatibility epochs (#712)
- phlo-nessie: synchronize provider version constants (#744)
- phlo-oauth2-proxy: harden custom image release validation (#683)
- phlo-oauth2-proxy: pin fixed xtext dependency (#684)
- phlo-oauth2-proxy: correct xtext module path
- phlo-oauth2-proxy: enforce provider core compatibility epochs (#712)
- phlo-observatory: isolate DLT staging and Dagster materialization (#668)
- phlo-observatory: make settings durable and fail closed (#695)
- phlo-observatory: reconcile v1 support claims with committed evidence (#696)
- phlo-observatory: enforce provider core compatibility epochs (#712)
- phlo-observatory: restore release-blocking dependency gate (#734)
- phlo-observatory-example: enforce provider core compatibility epochs (#712)
- phlo-openmetadata: remediate all Python type diagnostics (#665)
- phlo-openmetadata: enforce provider core compatibility epochs (#712)
- phlo-otel: enforce provider core compatibility epochs (#712)
- phlo-pandera: remediate all Python type diagnostics (#665)
- phlo-pandera: enforce provider core compatibility epochs (#712)
- phlo-pandera: synchronize provider version constants (#744)
- phlo-pgweb: enforce provider core compatibility epochs (#712)
- phlo-postgres: remediate all Python type diagnostics (#665)
- phlo-postgres: make settings durable and fail closed (#695)
- phlo-postgres: make durable JSON stores transactional (#706)
- phlo-postgres: enforce provider core compatibility epochs (#712)
- phlo-postgrest: harden custom image release validation (#683)
- phlo-postgrest: enforce provider core compatibility epochs (#712)
- phlo-prometheus: enforce provider core compatibility epochs (#712)
- phlo-rustfs: enforce provider core compatibility epochs (#712)
- phlo-sling: remediate all Python type diagnostics (#665)
- phlo-sling: enforce provider core compatibility epochs (#712)
- phlo-superset: enforce provider core compatibility epochs (#712)
- phlo-testing: remediate all Python type diagnostics (#665)
- phlo-testing: enforce provider core compatibility epochs (#712)
- phlo-traefik: enforce provider core compatibility epochs (#712)
- phlo-trino: remediate all Python type diagnostics (#665)
- phlo-trino: enforce provider core compatibility epochs (#712)

### Contributors
Thanks to our contributors for this release:
- @iamgp (226 commits)

## [phlo 0.12.1 + 1 packages] - 2026-07-09

### Fixed
- phlo: discover nested dbt transform projects (#572)
- phlo-dbt: discover nested dbt transform projects (#572)

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.12.0 + 33 packages] - 2026-07-09

### Added
- phlo: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo: add policy-driven table maintenance sensor (#267)
- phlo: add column-level lineage tracking with dbt manifest parser (#268)
- phlo: add schema registry for data contract enforcement (#269)
- phlo: retry logic, connection pooling, real branch diff (#273)
- phlo: capability-native integration hardening (#276)
- phlo: complete capability-boundary decoupling (#277)
- phlo: add observability backend capability (#278)
- phlo: add phlo-delta package for Delta Lake table storage (#280)
- phlo: add OTEL observability plugin (#282)
- phlo: broaden OTEL observability coverage (#283)
- phlo: extend otel readiness (#284)
- phlo: add clickstack observability package (#285)
- phlo: add phlo-clickhouse package for ClickHouse data plane (#287)
- phlo: add phlo-rustfs package for RustFS S3-compatible storage (#288)
- phlo: add phlo-sling package for database replication (#289)
- phlo: add authorization policy backend capability (#290)
- phlo: add authentication provider capability (#291)
- phlo: add RBAC sync controller and authz CLI (#292)
- phlo: add services ports command (#293)
- phlo: add local Traefik reverse proxy (#294)
- phlo: add package CLI wrappers for service containers (#295)
- phlo: add deterministic capability selection (#296)
- phlo: pymdx driven docs (#327)
- phlo: harden service discovery and add quickstart smoke (#451)
- phlo: expand regulated surface coverage (#466)
- phlo: add evidence, signatures, and governance operations (#467)
- phlo: add phlo MCP trace inspection tools (#468)
- phlo: add podman container backend
- phlo: add phlo doctor diagnostics
- phlo: polish workflow authoring path (#469)
- phlo: add project template gallery (#472)
- phlo: expand observatory v2 capability UI (#473)
- phlo: add package-driven workflow wizard (#503)
- phlo: add lakehouse helper utilities (#509)
- phlo: complete Observatory v2 runtime flows (#510)
- phlo: add provider-neutral decorator APIs (#512)
- phlo: add flow authoring decorators (#513)
- phlo: derive governance surface from declarations (#522)
- phlo: deepen observatory lakehouse experience (#527)
- phlo: decouple agent workflow capabilities (#531)
- phlo: add Iceberg 1.11 compatibility checks
- phlo: add agent observability operation context
- phlo: add logical relation references (#543)
- phlo: add dialect-aware synthetic key helper (#544)
- phlo: add typed workflow settings (#546)
- phlo: add partitioned SQL ingestion helper (#549)
- phlo: bridge dbt lineage into Python assets (#550)
- phlo: add Trino DataFrame read helpers (#551)
- phlo: improve workflow author ergonomics (#552)
- phlo: make logs command package-selectable (#553)
- phlo: add WAP reports and Observatory evidence (#558)
- phlo-alerting: complete capability-boundary decoupling (#277)
- phlo-alerting: expand regulated surface coverage (#466)
- phlo-api: complete capability-boundary decoupling (#277)
- phlo-api: add observability backend capability (#278)
- phlo-api: add clickstack observability package (#285)
- phlo-api: add authorization policy backend capability (#290)
- phlo-api: add authentication provider capability (#291)
- phlo-api: add RBAC sync controller and authz CLI (#292)
- phlo-api: add local Traefik reverse proxy (#294)
- phlo-api: add deterministic capability selection (#296)
- phlo-api: expand regulated surface coverage (#466)
- phlo-api: add phlo MCP trace inspection tools (#468)
- phlo-api: expand observatory v2 capability UI (#473)
- phlo-api: add package-driven workflow wizard (#503)
- phlo-api: complete Observatory v2 runtime flows (#510)
- phlo-api: deepen observatory lakehouse experience (#527)
- phlo-api: decouple agent workflow capabilities (#531)
- phlo-api: add Iceberg 1.11 compatibility checks
- phlo-api: add agent observability operation context
- phlo-api: add WAP reports and Observatory evidence (#558)
- phlo-clickhouse: add phlo-clickhouse package for ClickHouse data plane (#287)
- phlo-clickhouse: add local Traefik reverse proxy (#294)
- phlo-clickhouse: expand regulated surface coverage (#466)
- phlo-clickhouse: add podman container backend
- phlo-clickhouse: complete Observatory v2 runtime flows (#510)
- phlo-clickstack: add clickstack observability package (#285)
- phlo-clickstack: expand regulated surface coverage (#466)
- phlo-clickstack: add phlo MCP trace inspection tools (#468)
- phlo-clickstack: add podman container backend
- phlo-core-plugins: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dagster: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dagster: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo-dagster: add policy-driven table maintenance sensor (#267)
- phlo-dagster: capability-native integration hardening (#276)
- phlo-dagster: complete capability-boundary decoupling (#277)
- phlo-dagster: broaden OTEL observability coverage (#283)
- phlo-dagster: add local Traefik reverse proxy (#294)
- phlo-dagster: add deterministic capability selection (#296)
- phlo-dagster: expand regulated surface coverage (#466)
- phlo-dagster: add phlo MCP trace inspection tools (#468)
- phlo-dagster: add package-driven workflow wizard (#503)
- phlo-dagster: decouple agent workflow capabilities (#531)
- phlo-dagster: add WAP reports and Observatory evidence (#558)
- phlo-dbt: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dbt: capability-native integration hardening (#276)
- phlo-dbt: broaden OTEL observability coverage (#283)
- phlo-dbt: expand regulated surface coverage (#466)
- phlo-dbt: expand observatory v2 capability UI (#473)
- phlo-dbt: add package-driven workflow wizard (#503)
- phlo-dbt: add lakehouse helper utilities (#509)
- phlo-dbt: improve workflow author ergonomics (#552)
- phlo-delta: add phlo-delta package for Delta Lake table storage (#280)
- phlo-delta: add OTEL observability plugin (#282)
- phlo-delta: add clickstack observability package (#285)
- phlo-delta: add package CLI wrappers for service containers (#295)
- phlo-delta: expand observatory v2 capability UI (#473)
- phlo-delta: add lakehouse helper utilities (#509)
- phlo-dlt: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dlt: capability-native integration hardening (#276)
- phlo-dlt: broaden OTEL observability coverage (#283)
- phlo-dlt: add clickstack observability package (#285)
- phlo-dlt: add deterministic capability selection (#296)
- phlo-dlt: expand regulated surface coverage (#466)
- phlo-dlt: polish workflow authoring path (#469)
- phlo-dlt: add package-driven workflow wizard (#503)
- phlo-dlt: add provider-neutral decorator APIs (#512)
- phlo-dlt: decouple agent workflow capabilities (#531)
- phlo-dlt: add partitioned SQL ingestion helper (#549)
- phlo-dlt: improve workflow author ergonomics (#552)
- phlo-grafana: add observability backend capability (#278)
- phlo-hasura: complete capability-boundary decoupling (#277)
- phlo-iceberg: capability-native integration hardening (#276)
- phlo-iceberg: add OTEL observability plugin (#282)
- phlo-iceberg: expand observatory v2 capability UI (#473)
- phlo-iceberg: add lakehouse helper utilities (#509)
- phlo-iceberg: add Iceberg 1.11 compatibility checks
- phlo-lineage: add column-level lineage tracking with dbt manifest parser (#268)
- phlo-lineage: complete capability-boundary decoupling (#277)
- phlo-lineage: expand regulated surface coverage (#466)
- phlo-loki: complete capability-boundary decoupling (#277)
- phlo-loki: add observability backend capability (#278)
- phlo-mcp: add phlo MCP trace inspection tools (#468)
- phlo-mcp: decouple agent workflow capabilities (#531)
- phlo-mcp: add agent observability operation context
- phlo-minio: add phlo-sling package for database replication (#289)
- phlo-minio: add authorization policy backend capability (#290)
- phlo-minio: add local Traefik reverse proxy (#294)
- phlo-minio: add package CLI wrappers for service containers (#295)
- phlo-minio: expand regulated surface coverage (#466)
- phlo-minio: add podman container backend
- phlo-nessie: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo-nessie: retry logic, connection pooling, real branch diff (#273)
- phlo-nessie: capability-native integration hardening (#276)
- phlo-nessie: complete capability-boundary decoupling (#277)
- phlo-nessie: add local Traefik reverse proxy (#294)
- phlo-nessie: expand regulated surface coverage (#466)
- phlo-nessie: add Iceberg 1.11 compatibility checks
- phlo-oauth2-proxy: expand regulated surface coverage (#466)
- phlo-observatory: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-observatory: complete capability-boundary decoupling (#277)
- phlo-observatory: add observability backend capability (#278)
- phlo-observatory: expand observatory v2 capability UI (#473)
- phlo-observatory: add package-driven workflow wizard (#503)
- phlo-observatory: complete Observatory v2 runtime flows (#510)
- phlo-observatory: deepen observatory lakehouse experience (#527)
- phlo-observatory: add WAP reports and Observatory evidence (#558)
- phlo-observatory-example: complete capability-boundary decoupling (#277)
- phlo-openmetadata: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-openmetadata: complete capability-boundary decoupling (#277)
- phlo-openmetadata: expand regulated surface coverage (#466)
- phlo-openmetadata: add package-driven workflow wizard (#503)
- phlo-otel: add OTEL observability plugin (#282)
- phlo-otel: broaden OTEL observability coverage (#283)
- phlo-otel: extend otel readiness (#284)
- phlo-otel: add package CLI wrappers for service containers (#295)
- phlo-pandera: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-pandera: complete capability-boundary decoupling (#277)
- phlo-pandera: broaden OTEL observability coverage (#283)
- phlo-pandera: expand regulated surface coverage (#466)
- phlo-pandera: polish workflow authoring path (#469)
- phlo-pandera: expand observatory v2 capability UI (#473)
- phlo-pandera: add package-driven workflow wizard (#503)
- phlo-pandera: add lakehouse helper utilities (#509)
- phlo-pandera: add provider-neutral decorator APIs (#512)
- phlo-postgres: retry logic, connection pooling, real branch diff (#273)
- phlo-postgres: capability-native integration hardening (#276)
- phlo-postgres: add package CLI wrappers for service containers (#295)
- phlo-postgres: expand regulated surface coverage (#466)
- phlo-postgres: add podman container backend
- phlo-prometheus: add observability backend capability (#278)
- phlo-rustfs: add phlo-rustfs package for RustFS S3-compatible storage (#288)
- phlo-rustfs: add phlo-sling package for database replication (#289)
- phlo-rustfs: add authorization policy backend capability (#290)
- phlo-rustfs: complete Observatory v2 runtime flows (#510)
- phlo-sling: add phlo-sling package for database replication (#289)
- phlo-sling: expand regulated surface coverage (#466)
- phlo-sling: add package-driven workflow wizard (#503)
- phlo-sling: add lakehouse helper utilities (#509)
- phlo-sling: add provider-neutral decorator APIs (#512)
- phlo-sling: decouple agent workflow capabilities (#531)
- phlo-testing: capability-native integration hardening (#276)
- phlo-testing: complete capability-boundary decoupling (#277)
- phlo-testing: expand observatory v2 capability UI (#473)
- phlo-traefik: add local Traefik reverse proxy (#294)
- phlo-trino: capability-native integration hardening (#276)
- phlo-trino: complete capability-boundary decoupling (#277)
- phlo-trino: broaden OTEL observability coverage (#283)
- phlo-trino: add local Traefik reverse proxy (#294)
- phlo-trino: add package CLI wrappers for service containers (#295)
- phlo-trino: expand regulated surface coverage (#466)
- phlo-trino: add podman container backend
- phlo-trino: add Iceberg 1.11 compatibility checks
- phlo-trino: add Trino DataFrame read helpers (#551)
- phlo-trino: improve workflow author ergonomics (#552)

### Changed
- phlo: remove mock data, fix hardcoded ports, cursor-based alerting (#270)
- phlo: deduplicate manifest logic, add compile/run/test CLI commands (#271)
- phlo: remove remaining package boundary leaks (#279)
- phlo: remove phlo-metrics package (#286)
- phlo: code quality improvements batch (#369)
- phlo: extract shared dependency expansion logic (#430)
- phlo: hook and service test helpers (#434)
- phlo: unify yaml service plugins and test doubles (#443)
- phlo: consolidate plugin discovery cleanup paths (#444)
- phlo: deepen service package manifest resolution (#501)
- phlo: deepen services lifecycle planning (#498)
- phlo: deepen capability catalog registration (#502)
- phlo: deepen table store capability semantics (#500)
- phlo: deepen Observatory v2 read models (#499)
- phlo: centralize schema migration planning (#524)
- phlo: centralize plugin lifecycle registry (#526)
- phlo: centralize capability family registry (#525)
- phlo: collapse plugin boilerplate (#557)
- phlo: canonicalise observatory surfaces (#560)
- phlo-alerting: collapse plugin boilerplate (#557)
- phlo-alloy: code quality improvements batch (#369)
- phlo-alloy: collapse plugin boilerplate (#557)
- phlo-api: remove remaining package boundary leaks (#279)
- phlo-api: remove phlo-metrics package (#286)
- phlo-api: unify yaml service plugins and test doubles (#443)
- phlo-api: deepen Observatory v2 read models (#499)
- phlo-api: centralize plugin lifecycle registry (#526)
- phlo-api: centralize capability family registry (#525)
- phlo-api: collapse plugin boilerplate (#557)
- phlo-api: canonicalise observatory surfaces (#560)
- phlo-clickhouse: unify yaml service plugins and test doubles (#443)
- phlo-clickhouse: collapse plugin boilerplate (#557)
- phlo-clickstack: code quality improvements batch (#369)
- phlo-clickstack: collapse plugin boilerplate (#557)
- phlo-dagster: remove mock data, fix hardcoded ports, cursor-based alerting (#270)
- phlo-dagster: unify yaml service plugins and test doubles (#443)
- phlo-dagster: centralize capability family registry (#525)
- phlo-dagster: collapse plugin boilerplate (#557)
- phlo-dbt: deduplicate manifest logic, add compile/run/test CLI commands (#271)
- phlo-dbt: collapse plugin boilerplate (#557)
- phlo-delta: deepen table store capability semantics (#500)
- phlo-delta: centralize schema migration planning (#524)
- phlo-dlt: centralize plugin lifecycle registry (#526)
- phlo-dlt: collapse plugin boilerplate (#557)
- phlo-grafana: code quality improvements batch (#369)
- phlo-grafana: collapse plugin boilerplate (#557)
- phlo-hasura: unify yaml service plugins and test doubles (#443)
- phlo-hasura: collapse plugin boilerplate (#557)
- phlo-iceberg: remove remaining package boundary leaks (#279)
- phlo-iceberg: deepen table store capability semantics (#500)
- phlo-iceberg: centralize schema migration planning (#524)
- phlo-lineage: collapse plugin boilerplate (#557)
- phlo-loki: code quality improvements batch (#369)
- phlo-loki: collapse plugin boilerplate (#557)
- phlo-mcp: centralize capability family registry (#525)
- phlo-mcp: canonicalise observatory surfaces (#560)
- phlo-minio: unify yaml service plugins and test doubles (#443)
- phlo-minio: collapse plugin boilerplate (#557)
- phlo-nessie: remove remaining package boundary leaks (#279)
- phlo-nessie: code quality improvements batch (#369)
- phlo-nessie: collapse plugin boilerplate (#557)
- phlo-oauth2-proxy: collapse plugin boilerplate (#557)
- phlo-observatory: unify yaml service plugins and test doubles (#443)
- phlo-observatory: collapse plugin boilerplate (#557)
- phlo-observatory: canonicalise observatory surfaces (#560)
- phlo-openmetadata: remove remaining package boundary leaks (#279)
- phlo-openmetadata: code quality improvements batch (#369)
- phlo-openmetadata: centralize capability family registry (#525)
- phlo-openmetadata: collapse plugin boilerplate (#557)
- phlo-otel: remove phlo-metrics package (#286)
- phlo-pandera: centralize plugin lifecycle registry (#526)
- phlo-pandera: centralize capability family registry (#525)
- phlo-pandera: collapse plugin boilerplate (#557)
- phlo-postgres: code quality improvements batch (#369)
- phlo-postgres: collapse plugin boilerplate (#557)
- phlo-postgrest: remove remaining package boundary leaks (#279)
- phlo-postgrest: unify yaml service plugins and test doubles (#443)
- phlo-postgrest: collapse plugin boilerplate (#557)
- phlo-prometheus: unify yaml service plugins and test doubles (#443)
- phlo-prometheus: collapse plugin boilerplate (#557)
- phlo-rustfs: unify yaml service plugins and test doubles (#443)
- phlo-rustfs: collapse plugin boilerplate (#557)
- phlo-sling: collapse plugin boilerplate (#557)
- phlo-superset: remove remaining package boundary leaks (#279)
- phlo-superset: unify yaml service plugins and test doubles (#443)
- phlo-superset: collapse plugin boilerplate (#557)
- phlo-testing: remove phlo-metrics package (#286)
- phlo-testing: unify yaml service plugins and test doubles (#443)
- phlo-testing: collapse plugin boilerplate (#557)
- phlo-traefik: code quality improvements batch (#369)
- phlo-traefik: collapse plugin boilerplate (#557)
- phlo-trino: remove remaining package boundary leaks (#279)
- phlo-trino: code quality improvements batch (#369)
- phlo-trino: extract shared dependency expansion logic (#430)
- phlo-trino: collapse plugin boilerplate (#557)

### Fixed
- phlo: skip release-please if tag already exists
- phlo: fix cache, add partition transforms, deduplicate catalog properties (#272)
- phlo: remove stale package-specific artifacts (#275)
- phlo: stabilize workshop integration runtime (#297)
- phlo: unify release publish automation (#298)
- phlo: grant oidc to publish workflow callers (#299)
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo: add manual publish path for releases
- phlo: restore phlo release line and publish via ReleaseX
- phlo: publish releases with PyPI token
- phlo: clean up main release and dagster CI
- phlo: persist release auth for tagging
- phlo: only tag merged release commits
- phlo: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo: adopt ReleaseX release_set mode
- phlo: skip release-pr on non-releasable commits
- phlo: fetch tags for release publish
- phlo: sync phlo version to v0.7.5
- phlo: publish only phlo artifacts from release workflow
- phlo: build package-local dist artifacts for release publish
- phlo: honor configured schema migrator defaults in schema-migrate (#318)
- phlo: restore dbt CLI lineage import (#320)
- phlo: dbt lineage import discovery cycle (#323)
- phlo: make release publish rerun-safe
- phlo: add manual release publish trigger
- phlo: accept bare version in manual release trigger
- phlo: gather remaining release artifacts into root dist
- phlo: simplify release publish and disable docs workflow
- phlo: keep docs
- phlo: clean deploy gh-pages, preserve cairn, move pymdx to dev deps
- phlo: inject basePath into next.config for GitHub Pages
- phlo: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo: correctness fixes, dead code removal, and security hardening (#360)
- phlo: security hardening and config correctness (#362)
- phlo: CLI and plugin system correctness fixes (#361)
- phlo: correct 4 CLI correctness issues from batch #347 (#364)
- phlo: normalize tags dict in HookFilter.__post_init__ (#365)
- phlo: prevent info leak from exception cause chain (#366)
- phlo: proxy auth signing and project root resolution (#367)
- phlo: restrict CORS to configured origins (#427)
- phlo: resolve 10 audit findings across security batch (#431)
- phlo: address CLI test fragility, add utils tests, add Prettier hook (#432)
- phlo: harden plugin discovery imports (#435)
- phlo: lazy-load observatory settings dependency (#437)
- phlo: review regressions in Trino governance and pytest collection (#448)
- phlo: cairn CI races and artifact gaps (#449)
- phlo: address P1/P2 audit findings (#450)
- phlo: reject unsupported canonical deny policies (#459)
- phlo: correct PostgREST view RLS docs mismatch (#463)
- phlo: escape angle brackets in docstrings for MDX compatibility
- phlo: align scaffolding and service defaults (#474)
- phlo: unblock data engineering blog walkthrough
- phlo: prepare seamless workshop beta (#480)
- phlo: publish minio volume beta (#481)
- phlo: smooth workshop inspection commands
- phlo: smooth first workshop materialization
- phlo: harden service lifecycle and plugin boundaries (#484)
- phlo: polish CLI output and structured logging (#486)
- phlo: polish CLI feedback and runtime readiness (#487)
- phlo: harden docker-backed service fixes (#492)
- phlo: improve observatory react health (#505)
- phlo: repair nightly integration suite (#506)
- phlo: harden setup onboarding flow (#529)
- phlo: diagnose duplicate dagster assets (#545)
- phlo: include node properties in package data (#554)
- phlo: align package-owned port defaults (#555)
- phlo: discover project assets consistently (#556)
- phlo: harden CLI and API errors, stabilise live integrations (#561)
- phlo: resolve package service hosts (#571)
- phlo-alloy: stabilize workshop integration runtime (#297)
- phlo-api: stabilize workshop integration runtime (#297)
- phlo-api: restrict CORS to configured origins (#427)
- phlo-api: resolve 10 audit findings across security batch (#431)
- phlo-api: harden service lifecycle and plugin boundaries (#484)
- phlo-api: harden docker-backed service fixes (#492)
- phlo-api: align package-owned port defaults (#555)
- phlo-api: harden CLI and API errors, stabilise live integrations (#561)
- phlo-clickhouse: polish CLI output and structured logging (#486)
- phlo-clickhouse: harden CLI and API errors, stabilise live integrations (#561)
- phlo-clickhouse: resolve package service hosts (#571)
- phlo-clickstack: stabilize workshop integration runtime (#297)
- phlo-clickstack: harden service lifecycle and plugin boundaries (#484)
- phlo-clickstack: polish CLI output and structured logging (#486)
- phlo-clickstack: harden docker-backed service fixes (#492)
- phlo-clickstack: harden CLI and API errors, stabilise live integrations (#561)
- phlo-core-plugins: address P1/P2 audit findings (#450)
- phlo-dagster: remove stale package-specific artifacts (#275)
- phlo-dagster: stabilize workshop integration runtime (#297)
- phlo-dagster: clean up main release and dagster CI
- phlo-dagster: unblock data engineering blog walkthrough
- phlo-dagster: prepare seamless workshop beta (#480)
- phlo-dagster: smooth workshop inspection commands
- phlo-dagster: harden service lifecycle and plugin boundaries (#484)
- phlo-dagster: polish CLI output and structured logging (#486)
- phlo-dagster: polish CLI feedback and runtime readiness (#487)
- phlo-dagster: harden setup onboarding flow (#529)
- phlo-dagster: diagnose duplicate dagster assets (#545)
- phlo-dagster: align package-owned port defaults (#555)
- phlo-dagster: discover project assets consistently (#556)
- phlo-dbt: remove stale package-specific artifacts (#275)
- phlo-dbt: stabilize workshop integration runtime (#297)
- phlo-dbt: restore dbt CLI lineage import (#320)
- phlo-dbt: dbt lineage import discovery cycle (#323)
- phlo-dbt: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo-dbt: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo-dbt: polish CLI output and structured logging (#486)
- phlo-dbt: polish CLI feedback and runtime readiness (#487)
- phlo-dbt: discover project assets consistently (#556)
- phlo-dbt: resolve package service hosts (#571)
- phlo-delta: default Delta S3 endpoint to localhost (#302)
- phlo-delta: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-delta: repair nightly integration suite (#506)
- phlo-delta: harden CLI and API errors, stabilise live integrations (#561)
- phlo-dlt: stabilize workshop integration runtime (#297)
- phlo-dlt: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo-dlt: align scaffolding and service defaults (#474)
- phlo-dlt: unblock data engineering blog walkthrough
- phlo-dlt: harden service lifecycle and plugin boundaries (#484)
- phlo-dlt: polish CLI output and structured logging (#486)
- phlo-dlt: polish CLI feedback and runtime readiness (#487)
- phlo-dlt: harden CLI and API errors, stabilise live integrations (#561)
- phlo-grafana: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: remove stale package-specific artifacts (#275)
- phlo-hasura: stabilize workshop integration runtime (#297)
- phlo-hasura: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-hasura: resolve 10 audit findings across security batch (#431)
- phlo-hasura: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: polish CLI output and structured logging (#486)
- phlo-hasura: resolve package service hosts (#571)
- phlo-iceberg: fix cache, add partition transforms, deduplicate catalog properties (#272)
- phlo-iceberg: stabilize workshop integration runtime (#297)
- phlo-iceberg: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-iceberg: smooth first workshop materialization
- phlo-iceberg: repair nightly integration suite (#506)
- phlo-iceberg: harden CLI and API errors, stabilise live integrations (#561)
- phlo-lineage: remove stale package-specific artifacts (#275)
- phlo-lineage: stabilize workshop integration runtime (#297)
- phlo-lineage: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-lineage: restore dbt CLI lineage import (#320)
- phlo-lineage: smooth workshop inspection commands
- phlo-lineage: polish CLI output and structured logging (#486)
- phlo-lineage: harden CLI and API errors, stabilise live integrations (#561)
- phlo-loki: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: stabilize workshop integration runtime (#297)
- phlo-minio: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-minio: align scaffolding and service defaults (#474)
- phlo-minio: unblock data engineering blog walkthrough
- phlo-minio: publish minio volume beta (#481)
- phlo-minio: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: polish CLI output and structured logging (#486)
- phlo-minio: align package-owned port defaults (#555)
- phlo-minio: harden CLI and API errors, stabilise live integrations (#561)
- phlo-nessie: stabilize workshop integration runtime (#297)
- phlo-nessie: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-nessie: align scaffolding and service defaults (#474)
- phlo-nessie: unblock data engineering blog walkthrough
- phlo-nessie: smooth workshop inspection commands
- phlo-nessie: harden service lifecycle and plugin boundaries (#484)
- phlo-nessie: polish CLI output and structured logging (#486)
- phlo-nessie: align package-owned port defaults (#555)
- phlo-nessie: harden CLI and API errors, stabilise live integrations (#561)
- phlo-nessie: resolve package service hosts (#571)
- phlo-observatory: remove stale package-specific artifacts (#275)
- phlo-observatory: stabilize workshop integration runtime (#297)
- phlo-observatory: harden service lifecycle and plugin boundaries (#484)
- phlo-observatory: harden docker-backed service fixes (#492)
- phlo-observatory: improve observatory react health (#505)
- phlo-observatory: align package-owned port defaults (#555)
- phlo-observatory: harden CLI and API errors, stabilise live integrations (#561)
- phlo-openmetadata: stabilize workshop integration runtime (#297)
- phlo-openmetadata: review regressions in Trino governance and pytest collection (#448)
- phlo-openmetadata: polish CLI output and structured logging (#486)
- phlo-openmetadata: resolve package service hosts (#571)
- phlo-pandera: remove stale package-specific artifacts (#275)
- phlo-pandera: stabilize workshop integration runtime (#297)
- phlo-pandera: correctness fixes, dead code removal, and security hardening (#360)
- phlo-pandera: align scaffolding and service defaults (#474)
- phlo-pandera: unblock data engineering blog walkthrough
- phlo-pandera: harden service lifecycle and plugin boundaries (#484)
- phlo-pandera: polish CLI output and structured logging (#486)
- phlo-pandera: polish CLI feedback and runtime readiness (#487)
- phlo-pandera: repair nightly integration suite (#506)
- phlo-pandera: harden CLI and API errors, stabilise live integrations (#561)
- phlo-postgres: stabilize workshop integration runtime (#297)
- phlo-postgres: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-postgres: align scaffolding and service defaults (#474)
- phlo-postgres: polish CLI output and structured logging (#486)
- phlo-postgres: polish CLI feedback and runtime readiness (#487)
- phlo-postgres: align package-owned port defaults (#555)
- phlo-postgrest: remove stale package-specific artifacts (#275)
- phlo-postgrest: stabilize workshop integration runtime (#297)
- phlo-postgrest: resolve 10 audit findings across security batch (#431)
- phlo-postgrest: correct PostgREST view RLS docs mismatch (#463)
- phlo-postgrest: harden service lifecycle and plugin boundaries (#484)
- phlo-postgrest: polish CLI output and structured logging (#486)
- phlo-postgrest: harden docker-backed service fixes (#492)
- phlo-postgrest: resolve package service hosts (#571)
- phlo-prometheus: harden service lifecycle and plugin boundaries (#484)
- phlo-rustfs: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-sling: stabilize workshop integration runtime (#297)
- phlo-sling: polish CLI output and structured logging (#486)
- phlo-superset: remove stale package-specific artifacts (#275)
- phlo-superset: stabilize workshop integration runtime (#297)
- phlo-superset: resolve 10 audit findings across security batch (#431)
- phlo-superset: harden service lifecycle and plugin boundaries (#484)
- phlo-testing: remove stale package-specific artifacts (#275)
- phlo-testing: resolve 10 audit findings across security batch (#431)
- phlo-trino: remove stale package-specific artifacts (#275)
- phlo-trino: stabilize workshop integration runtime (#297)
- phlo-trino: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-trino: review regressions in Trino governance and pytest collection (#448)
- phlo-trino: align scaffolding and service defaults (#474)
- phlo-trino: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: polish CLI output and structured logging (#486)
- phlo-trino: polish CLI feedback and runtime readiness (#487)
- phlo-trino: repair nightly integration suite (#506)
- phlo-trino: include node properties in package data (#554)
- phlo-trino: align package-owned port defaults (#555)
- phlo-trino: harden CLI and API errors, stabilise live integrations (#561)

### Contributors
Thanks to our contributors for this release:
- @iamgp (873 commits)

## [phlo 0.11.0 + 12 packages] - 2026-06-11

### Added
- phlo: derive governance surface from declarations (#522)
- phlo: deepen observatory lakehouse experience (#527)
- phlo: decouple agent workflow capabilities (#531)
- phlo: add Iceberg 1.11 compatibility checks
- phlo: add agent observability operation context
- phlo: add logical relation references (#543)
- phlo: add dialect-aware synthetic key helper (#544)
- phlo: add typed workflow settings (#546)
- phlo: add partitioned SQL ingestion helper (#549)
- phlo: bridge dbt lineage into Python assets (#550)
- phlo: add Trino DataFrame read helpers (#551)
- phlo: improve workflow author ergonomics (#552)
- phlo: make logs command package-selectable (#553)
- phlo-api: deepen observatory lakehouse experience (#527)
- phlo-api: decouple agent workflow capabilities (#531)
- phlo-api: add Iceberg 1.11 compatibility checks
- phlo-api: add agent observability operation context
- phlo-dagster: decouple agent workflow capabilities (#531)
- phlo-dbt: improve workflow author ergonomics (#552)
- phlo-dlt: decouple agent workflow capabilities (#531)
- phlo-dlt: add partitioned SQL ingestion helper (#549)
- phlo-dlt: improve workflow author ergonomics (#552)
- phlo-iceberg: add Iceberg 1.11 compatibility checks
- phlo-mcp: decouple agent workflow capabilities (#531)
- phlo-mcp: add agent observability operation context
- phlo-nessie: add Iceberg 1.11 compatibility checks
- phlo-observatory: deepen observatory lakehouse experience (#527)
- phlo-sling: decouple agent workflow capabilities (#531)
- phlo-trino: add Iceberg 1.11 compatibility checks
- phlo-trino: add Trino DataFrame read helpers (#551)
- phlo-trino: improve workflow author ergonomics (#552)

### Changed
- phlo: centralize schema migration planning (#524)
- phlo: centralize plugin lifecycle registry (#526)
- phlo: centralize capability family registry (#525)
- phlo-api: centralize plugin lifecycle registry (#526)
- phlo-api: centralize capability family registry (#525)
- phlo-dagster: centralize capability family registry (#525)
- phlo-dlt: centralize plugin lifecycle registry (#526)
- phlo-iceberg: centralize schema migration planning (#524)
- phlo-mcp: centralize capability family registry (#525)

### Fixed
- phlo: harden setup onboarding flow (#529)
- phlo: diagnose duplicate dagster assets (#545)
- phlo: include node properties in package data (#554)
- phlo: align package-owned port defaults (#555)
- phlo: discover project assets consistently (#556)
- phlo-api: align package-owned port defaults (#555)
- phlo-dagster: harden setup onboarding flow (#529)
- phlo-dagster: diagnose duplicate dagster assets (#545)
- phlo-dagster: align package-owned port defaults (#555)
- phlo-dagster: discover project assets consistently (#556)
- phlo-dbt: discover project assets consistently (#556)
- phlo-minio: align package-owned port defaults (#555)
- phlo-nessie: align package-owned port defaults (#555)
- phlo-observatory: align package-owned port defaults (#555)
- phlo-postgres: align package-owned port defaults (#555)
- phlo-trino: include node properties in package data (#554)
- phlo-trino: align package-owned port defaults (#555)

### Contributors
Thanks to our contributors for this release:
- @iamgp (74 commits)

## Unreleased

### Added
- phlo, phlo-api, phlo-dagster, phlo-dlt, phlo-mcp, phlo-sling: complete agent-first CLI and MCP operate loop with scoped mutations, authoring tools, introspection, JSON envelopes, audit logs, pagination, and live Dagster operations.

## [phlo 0.10.0 + 7 packages] - 2026-05-18

### Added
- phlo: complete Observatory v2 runtime flows (#510)
- phlo: add provider-neutral decorator APIs (#512)
- phlo: add flow authoring decorators (#513)
- phlo-api: complete Observatory v2 runtime flows (#510)
- phlo-clickhouse: complete Observatory v2 runtime flows (#510)
- phlo-dlt: add provider-neutral decorator APIs (#512)
- phlo-observatory: complete Observatory v2 runtime flows (#510)
- phlo-pandera: add provider-neutral decorator APIs (#512)
- phlo-rustfs: complete Observatory v2 runtime flows (#510)
- phlo-sling: add provider-neutral decorator APIs (#512)

### Contributors
Thanks to our contributors for this release:
- @iamgp (10 commits)

## [phlo 0.9.0 + 11 packages] - 2026-05-16

### Added
- phlo: add package-driven workflow wizard (#503)
- phlo: add lakehouse helper utilities (#509)
- phlo-api: add package-driven workflow wizard (#503)
- phlo-dagster: add package-driven workflow wizard (#503)
- phlo-dbt: add package-driven workflow wizard (#503)
- phlo-dbt: add lakehouse helper utilities (#509)
- phlo-delta: add lakehouse helper utilities (#509)
- phlo-dlt: add package-driven workflow wizard (#503)
- phlo-iceberg: add lakehouse helper utilities (#509)
- phlo-observatory: add package-driven workflow wizard (#503)
- phlo-openmetadata: add package-driven workflow wizard (#503)
- phlo-pandera: add package-driven workflow wizard (#503)
- phlo-pandera: add lakehouse helper utilities (#509)
- phlo-sling: add package-driven workflow wizard (#503)
- phlo-sling: add lakehouse helper utilities (#509)

### Changed
- phlo: deepen service package manifest resolution (#501)
- phlo: deepen services lifecycle planning (#498)
- phlo: deepen capability catalog registration (#502)
- phlo: deepen table store capability semantics (#500)
- phlo: deepen Observatory v2 read models (#499)
- phlo-api: deepen Observatory v2 read models (#499)
- phlo-delta: deepen table store capability semantics (#500)
- phlo-iceberg: deepen table store capability semantics (#500)

### Fixed
- phlo: improve observatory react health (#505)
- phlo: repair nightly integration suite (#506)
- phlo-delta: repair nightly integration suite (#506)
- phlo-iceberg: repair nightly integration suite (#506)
- phlo-observatory: improve observatory react health (#505)
- phlo-pandera: repair nightly integration suite (#506)
- phlo-trino: repair nightly integration suite (#506)

### Contributors
Thanks to our contributors for this release:
- @iamgp (32 commits)

## [phlo 0.8.3 + 21 packages] - 2026-05-05

### Fixed
- phlo: harden service lifecycle and plugin boundaries (#484)
- phlo: polish CLI output and structured logging (#486)
- phlo: polish CLI feedback and runtime readiness (#487)
- phlo: harden docker-backed service fixes (#492)
- phlo-api: harden service lifecycle and plugin boundaries (#484)
- phlo-api: harden docker-backed service fixes (#492)
- phlo-clickhouse: polish CLI output and structured logging (#486)
- phlo-clickstack: harden service lifecycle and plugin boundaries (#484)
- phlo-clickstack: polish CLI output and structured logging (#486)
- phlo-clickstack: harden docker-backed service fixes (#492)
- phlo-dagster: harden service lifecycle and plugin boundaries (#484)
- phlo-dagster: polish CLI output and structured logging (#486)
- phlo-dagster: polish CLI feedback and runtime readiness (#487)
- phlo-dbt: polish CLI output and structured logging (#486)
- phlo-dbt: polish CLI feedback and runtime readiness (#487)
- phlo-dlt: harden service lifecycle and plugin boundaries (#484)
- phlo-dlt: polish CLI output and structured logging (#486)
- phlo-dlt: polish CLI feedback and runtime readiness (#487)
- phlo-grafana: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: polish CLI output and structured logging (#486)
- phlo-lineage: polish CLI output and structured logging (#486)
- phlo-loki: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: polish CLI output and structured logging (#486)
- phlo-nessie: harden service lifecycle and plugin boundaries (#484)
- phlo-nessie: polish CLI output and structured logging (#486)
- phlo-observatory: harden service lifecycle and plugin boundaries (#484)
- phlo-observatory: harden docker-backed service fixes (#492)
- phlo-openmetadata: polish CLI output and structured logging (#486)
- phlo-pandera: harden service lifecycle and plugin boundaries (#484)
- phlo-pandera: polish CLI output and structured logging (#486)
- phlo-pandera: polish CLI feedback and runtime readiness (#487)
- phlo-postgres: polish CLI output and structured logging (#486)
- phlo-postgres: polish CLI feedback and runtime readiness (#487)
- phlo-postgrest: harden service lifecycle and plugin boundaries (#484)
- phlo-postgrest: polish CLI output and structured logging (#486)
- phlo-postgrest: harden docker-backed service fixes (#492)
- phlo-prometheus: harden service lifecycle and plugin boundaries (#484)
- phlo-sling: polish CLI output and structured logging (#486)
- phlo-superset: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: polish CLI output and structured logging (#486)
- phlo-trino: polish CLI feedback and runtime readiness (#487)

### Contributors
Thanks to our contributors for this release:
- @iamgp (48 commits)

## [phlo 0.8.2 + 7 packages] - 2026-05-03

### Fixed
- phlo-dagster: smooth first workshop materialization
- phlo-dlt: smooth first workshop materialization
- phlo: smooth first workshop materialization
- phlo-iceberg: smooth first workshop materialization
- phlo-lineage: smooth first workshop materialization
- phlo-minio: smooth first workshop materialization
- phlo-nessie: smooth first workshop materialization
- phlo-pandera: smooth first workshop materialization

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.8.0 + 25 packages] - 2026-05-03

### Added
- phlo: pymdx driven docs (#327)
- phlo: harden service discovery and add quickstart smoke (#451)
- phlo: expand regulated surface coverage (#466)
- phlo: add evidence, signatures, and governance operations (#467)
- phlo: add phlo MCP trace inspection tools (#468)
- phlo: add podman container backend
- phlo: add phlo doctor diagnostics
- phlo: polish workflow authoring path (#469)
- phlo: add project template gallery (#472)
- phlo: expand observatory v2 capability UI (#473)
- phlo-alerting: expand regulated surface coverage (#466)
- phlo-api: expand regulated surface coverage (#466)
- phlo-api: add phlo MCP trace inspection tools (#468)
- phlo-api: expand observatory v2 capability UI (#473)
- phlo-clickhouse: expand regulated surface coverage (#466)
- phlo-clickhouse: add podman container backend
- phlo-clickstack: expand regulated surface coverage (#466)
- phlo-clickstack: add phlo MCP trace inspection tools (#468)
- phlo-clickstack: add podman container backend
- phlo-dagster: expand regulated surface coverage (#466)
- phlo-dagster: add phlo MCP trace inspection tools (#468)
- phlo-dbt: expand regulated surface coverage (#466)
- phlo-dbt: expand observatory v2 capability UI (#473)
- phlo-delta: expand observatory v2 capability UI (#473)
- phlo-dlt: expand regulated surface coverage (#466)
- phlo-dlt: polish workflow authoring path (#469)
- phlo-iceberg: expand observatory v2 capability UI (#473)
- phlo-lineage: expand regulated surface coverage (#466)
- phlo-mcp: add phlo MCP trace inspection tools (#468)
- phlo-minio: expand regulated surface coverage (#466)
- phlo-minio: add podman container backend
- phlo-nessie: expand regulated surface coverage (#466)
- phlo-oauth2-proxy: expand regulated surface coverage (#466)
- phlo-observatory: expand observatory v2 capability UI (#473)
- phlo-openmetadata: expand regulated surface coverage (#466)
- phlo-pandera: expand regulated surface coverage (#466)
- phlo-pandera: polish workflow authoring path (#469)
- phlo-pandera: expand observatory v2 capability UI (#473)
- phlo-postgres: expand regulated surface coverage (#466)
- phlo-postgres: add podman container backend
- phlo-sling: expand regulated surface coverage (#466)
- phlo-testing: expand observatory v2 capability UI (#473)
- phlo-trino: expand regulated surface coverage (#466)
- phlo-trino: add podman container backend

### Changed
- phlo: code quality improvements batch (#369)
- phlo: extract shared dependency expansion logic (#430)
- phlo: hook and service test helpers (#434)
- phlo: unify yaml service plugins and test doubles (#443)
- phlo: consolidate plugin discovery cleanup paths (#444)
- phlo-api: unify yaml service plugins and test doubles (#443)
- phlo-clickhouse: unify yaml service plugins and test doubles (#443)
- phlo-clickstack: code quality improvements batch (#369)
- phlo-dagster: unify yaml service plugins and test doubles (#443)
- phlo-hasura: unify yaml service plugins and test doubles (#443)
- phlo-minio: unify yaml service plugins and test doubles (#443)
- phlo-nessie: code quality improvements batch (#369)
- phlo-observatory: unify yaml service plugins and test doubles (#443)
- phlo-openmetadata: code quality improvements batch (#369)
- phlo-postgres: code quality improvements batch (#369)
- phlo-postgrest: unify yaml service plugins and test doubles (#443)
- phlo-superset: unify yaml service plugins and test doubles (#443)
- phlo-testing: unify yaml service plugins and test doubles (#443)
- phlo-trino: code quality improvements batch (#369)
- phlo-trino: extract shared dependency expansion logic (#430)

### Fixed
- phlo: add manual release publish trigger
- phlo: accept bare version in manual release trigger
- phlo: gather remaining release artifacts into root dist
- phlo: simplify release publish and disable docs workflow
- phlo: keep docs
- phlo: clean deploy gh-pages, preserve cairn, move pymdx to dev deps
- phlo: inject basePath into next.config for GitHub Pages
- phlo: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo: correctness fixes, dead code removal, and security hardening (#360)
- phlo: security hardening and config correctness (#362)
- phlo: CLI and plugin system correctness fixes (#361)
- phlo: correct 4 CLI correctness issues from batch #347 (#364)
- phlo: normalize tags dict in HookFilter.__post_init__ (#365)
- phlo: prevent info leak from exception cause chain (#366)
- phlo: proxy auth signing and project root resolution (#367)
- phlo: restrict CORS to configured origins (#427)
- phlo: resolve 10 audit findings across security batch (#431)
- phlo: address CLI test fragility, add utils tests, add Prettier hook (#432)
- phlo: harden plugin discovery imports (#435)
- phlo: lazy-load observatory settings dependency (#437)
- phlo: review regressions in Trino governance and pytest collection (#448)
- phlo: cairn CI races and artifact gaps (#449)
- phlo: address P1/P2 audit findings (#450)
- phlo: reject unsupported canonical deny policies (#459)
- phlo: correct PostgREST view RLS docs mismatch (#463)
- phlo: escape angle brackets in docstrings for MDX compatibility
- phlo: align scaffolding and service defaults (#474)
- phlo-api: restrict CORS to configured origins (#427)
- phlo-api: resolve 10 audit findings across security batch (#431)
- phlo-core-plugins: address P1/P2 audit findings (#450)
- phlo-dbt: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo-dbt: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo-dlt: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo-dlt: align scaffolding and service defaults (#474)
- phlo-hasura: resolve 10 audit findings across security batch (#431)
- phlo-minio: align scaffolding and service defaults (#474)
- phlo-nessie: align scaffolding and service defaults (#474)
- phlo-openmetadata: review regressions in Trino governance and pytest collection (#448)
- phlo-pandera: correctness fixes, dead code removal, and security hardening (#360)
- phlo-pandera: align scaffolding and service defaults (#474)
- phlo-postgres: align scaffolding and service defaults (#474)
- phlo-postgrest: resolve 10 audit findings across security batch (#431)
- phlo-postgrest: correct PostgREST view RLS docs mismatch (#463)
- phlo-superset: resolve 10 audit findings across security batch (#431)
- phlo-testing: resolve 10 audit findings across security batch (#431)
- phlo-trino: review regressions in Trino governance and pytest collection (#448)
- phlo-trino: align scaffolding and service defaults (#474)

### Contributors
Thanks to our contributors for this release:
- @iamgp (139 commits)

## [phlo 0.7.10] - 2026-03-31

### Fixed
- phlo: make release publish rerun-safe

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.7.9 + 1 packages] - 2026-03-30

### Fixed
- phlo: dbt lineage import discovery cycle (#323)
- phlo-dbt: dbt lineage import discovery cycle (#323)

### Contributors
Thanks to our contributors for this release:
- @iamgp (5 commits)

## [phlo 0.7.8 + 2 packages] - 2026-03-28

### Fixed
- phlo: build package-local dist artifacts for release publish
- phlo: honor configured schema migrator defaults in schema-migrate (#318)
- phlo: restore dbt CLI lineage import (#320)
- phlo-dbt: restore dbt CLI lineage import (#320)
- phlo-lineage: restore dbt CLI lineage import (#320)

### Contributors
Thanks to our contributors for this release:
- @iamgp (5 commits)

## [phlo 0.7.7] - 2026-03-28

### Fixed
- phlo: publish only phlo artifacts from release workflow

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.7.6] - 2026-03-28

### Fixed
- phlo: fetch tags for release publish
- phlo: sync phlo version to v0.7.5

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.7.4] - 2026-03-28

### Fixed
- phlo: skip release-pr on non-releasable commits

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.7.3 + 9 packages] - 2026-03-28

### Fixed
- phlo: only tag merged release commits
- phlo: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo: adopt ReleaseX release_set mode
- phlo-delta: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-hasura: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-iceberg: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-lineage: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-minio: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-nessie: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-postgres: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-rustfs: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-trino: centralize Docker hostname resolution for host-side CLI portability (#308)

### Contributors
Thanks to our contributors for this release:
- @iamgp (13 commits)

## [phlo 0.7.2, phlo-alerting 0.2.3, phlo-alloy 0.2.3, phlo-api 0.2.3, phlo-clickhouse 0.2.3, phlo-clickstack 0.2.3, phlo-core-plugins 0.2.3, phlo-dagster 0.2.3, phlo-dbt 0.2.3, phlo-delta 0.2.3, phlo-dlt 0.2.3, phlo-grafana 0.2.3, phlo-hasura 0.2.3, phlo-iceberg 0.2.3, phlo-lineage 0.2.3, phlo-loki 0.2.3, phlo-minio 0.2.3, phlo-nessie 0.2.3, phlo-observatory 0.2.3, phlo-observatory-example 0.2.3, phlo-openmetadata 0.2.3, phlo-otel 0.2.3, phlo-pandera 0.2.3, phlo-pgweb 0.2.3, phlo-postgres 0.2.3, phlo-postgrest 0.2.3, phlo-prometheus 0.2.3, phlo-rustfs 0.2.3, phlo-sling 0.2.3, phlo-superset 0.2.3, phlo-testing 0.2.3, phlo-traefik 0.2.3, phlo-trino 0.2.3] - 2026-03-27

### Fixed
- phlo: publish releases with PyPI token

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [phlo 0.7.1, phlo-alerting 0.2.2, phlo-alloy 0.2.2, phlo-api 0.2.2, phlo-clickhouse 0.2.2, phlo-clickstack 0.2.2, phlo-core-plugins 0.2.2, phlo-dagster 0.2.2, phlo-dbt 0.2.2, phlo-delta 0.2.2, phlo-dlt 0.2.2, phlo-grafana 0.2.2, phlo-hasura 0.2.2, phlo-iceberg 0.2.2, phlo-lineage 0.2.2, phlo-loki 0.2.2, phlo-minio 0.2.2, phlo-nessie 0.2.2, phlo-observatory 0.2.2, phlo-observatory-example 0.2.2, phlo-openmetadata 0.2.2, phlo-otel 0.2.2, phlo-pandera 0.2.2, phlo-pgweb 0.2.2, phlo-postgres 0.2.2, phlo-postgrest 0.2.2, phlo-prometheus 0.2.2, phlo-rustfs 0.2.2, phlo-sling 0.2.2, phlo-superset 0.2.2, phlo-testing 0.2.2, phlo-traefik 0.2.2, phlo-trino 0.2.2] - 2026-03-27

### Fixed
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo: add manual publish path for releases
- phlo: restore phlo release line and publish via ReleaseX
- phlo-delta: default Delta S3 endpoint to localhost (#302)

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [phlo 0.1.1, phlo-alerting 0.2.1, phlo-alloy 0.2.1, phlo-api 0.2.1, phlo-clickhouse 0.2.1, phlo-clickstack 0.2.1, phlo-core-plugins 0.2.1, phlo-dagster 0.2.1, phlo-dbt 0.2.1, phlo-delta 0.2.1, phlo-dlt 0.2.1, phlo-grafana 0.2.1, phlo-hasura 0.2.1, phlo-iceberg 0.2.1, phlo-lineage 0.2.1, phlo-loki 0.2.1, phlo-minio 0.2.1, phlo-nessie 0.2.1, phlo-observatory 0.2.1, phlo-observatory-example 0.2.1, phlo-openmetadata 0.2.1, phlo-otel 0.2.1, phlo-pandera 0.2.1, phlo-pgweb 0.2.1, phlo-postgres 0.2.1, phlo-postgrest 0.2.1, phlo-prometheus 0.2.1, phlo-rustfs 0.2.1, phlo-sling 0.2.1, phlo-superset 0.2.1, phlo-testing 0.2.1, phlo-traefik 0.2.1, phlo-trino 0.2.1] - 2026-03-27

### Fixed
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo-delta: default Delta S3 endpoint to localhost (#302)

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [0.7.0](https://github.com/phlohouse/phlo/compare/v0.6.0...v0.7.0) (2026-03-16)


### Features

* add authentication provider capability ([#291](https://github.com/phlohouse/phlo/issues/291)) ([978fbdb](https://github.com/phlohouse/phlo/commit/978fbdb20c9cd04d234dada1c5b47d979f740d04))
* add authorization policy backend capability ([#290](https://github.com/phlohouse/phlo/issues/290)) ([2a55298](https://github.com/phlohouse/phlo/commit/2a55298b77a41ba5e3ff25c700ccce37584eb195))
* add clickstack observability package ([#285](https://github.com/phlohouse/phlo/issues/285)) ([7b610b1](https://github.com/phlohouse/phlo/commit/7b610b15e14c2b8450394d4a3a06978e0f35c6b8))
* add column-level lineage tracking with dbt manifest parser ([#268](https://github.com/phlohouse/phlo/issues/268)) ([641a19f](https://github.com/phlohouse/phlo/commit/641a19f390eb8a5c52f8f0ff6f869f6af5ab6336))
* add deterministic capability selection ([#296](https://github.com/phlohouse/phlo/issues/296)) ([6391b60](https://github.com/phlohouse/phlo/commit/6391b600bbfbf5f24e7841efa0d43c7f769a9ba0))
* add local Traefik reverse proxy ([#294](https://github.com/phlohouse/phlo/issues/294)) ([069bd23](https://github.com/phlohouse/phlo/commit/069bd237fd31506ed9935dfeb14e91988caac80c))
* add observability backend capability ([#278](https://github.com/phlohouse/phlo/issues/278)) ([c241268](https://github.com/phlohouse/phlo/commit/c24126828e6a178e327a1d939393dcf12ef0c9c9))
* add OTEL observability plugin ([#282](https://github.com/phlohouse/phlo/issues/282)) ([e394b84](https://github.com/phlohouse/phlo/commit/e394b84136ab4ce3b47ab6ba219354e9715b67ff))
* add package CLI wrappers for service containers ([#295](https://github.com/phlohouse/phlo/issues/295)) ([2ed0bf5](https://github.com/phlohouse/phlo/commit/2ed0bf5ad126e8e2fbf51f9982ac1c2f75481242))
* add phlo-clickhouse package for ClickHouse data plane ([#287](https://github.com/phlohouse/phlo/issues/287)) ([88ce96e](https://github.com/phlohouse/phlo/commit/88ce96e64eb16102f73613cc55a8291c954b65d8))
* add phlo-delta package for Delta Lake table storage ([#280](https://github.com/phlohouse/phlo/issues/280)) ([5c5e9de](https://github.com/phlohouse/phlo/commit/5c5e9defe206b64cb580d87d30cba6b51099843b))
* add phlo-rustfs package for RustFS S3-compatible storage ([#288](https://github.com/phlohouse/phlo/issues/288)) ([1de1089](https://github.com/phlohouse/phlo/commit/1de1089b625997097af8587417e76e43dd93ef61))
* add phlo-sling package for database replication ([#289](https://github.com/phlohouse/phlo/issues/289)) ([61b1733](https://github.com/phlohouse/phlo/commit/61b173387d1cf07cde677c55c3ddbdf2e033d067))
* add policy-driven table maintenance sensor ([#267](https://github.com/phlohouse/phlo/issues/267)) ([67b245f](https://github.com/phlohouse/phlo/commit/67b245f3c5990924abc16605de32508f731d2920))
* add RBAC sync controller and authz CLI ([#292](https://github.com/phlohouse/phlo/issues/292)) ([ea1b39b](https://github.com/phlohouse/phlo/commit/ea1b39b3d51824a84d250b9426f41a7fa2ccf32e))
* add schema registry for data contract enforcement ([#269](https://github.com/phlohouse/phlo/issues/269)) ([b180cb6](https://github.com/phlohouse/phlo/commit/b180cb6eaa6c2dfc207480f8f2b5aab7d57166a8))
* add services ports command ([#293](https://github.com/phlohouse/phlo/issues/293)) ([64143fd](https://github.com/phlohouse/phlo/commit/64143fd647214f06f4d41f06ff210eb5407d106f))
* add transformation_providers plugin type and plugin architecture docs ([#265](https://github.com/phlohouse/phlo/issues/265)) ([915bf83](https://github.com/phlohouse/phlo/commit/915bf83ea440bd9d001487955bbfc615aa6b90fb))
* add WAP lifecycle sensors for automated write-audit-publish ([#266](https://github.com/phlohouse/phlo/issues/266)) ([4656510](https://github.com/phlohouse/phlo/commit/46565106f1be736af8b7ac082875ce83348d04ff))
* broaden OTEL observability coverage ([#283](https://github.com/phlohouse/phlo/issues/283)) ([ba13754](https://github.com/phlohouse/phlo/commit/ba137542668151e904c07fee59011784d7383b1f))
* capability-native integration hardening ([#276](https://github.com/phlohouse/phlo/issues/276)) ([1380e9a](https://github.com/phlohouse/phlo/commit/1380e9a1c612d6dbf6c2410ecfe49d2ef91576e7))
* complete capability-boundary decoupling ([#277](https://github.com/phlohouse/phlo/issues/277)) ([f902df0](https://github.com/phlohouse/phlo/commit/f902df0759cb426b909d6f6b291ab860bd8fe8c3))
* extend otel readiness ([#284](https://github.com/phlohouse/phlo/issues/284)) ([f6dd31c](https://github.com/phlohouse/phlo/commit/f6dd31ccdad15c600de838531f966c4185b4eeb6))
* **phlo-nessie, phlo-postgres:** retry logic, connection pooling, real branch diff ([#273](https://github.com/phlohouse/phlo/issues/273)) ([1b82ba1](https://github.com/phlohouse/phlo/commit/1b82ba1b0122fa98cc877724d4d6ba0f426f4dd9))


### Bug Fixes

* grant oidc to publish workflow callers ([#299](https://github.com/phlohouse/phlo/issues/299)) ([dc99747](https://github.com/phlohouse/phlo/commit/dc99747b3916e56ffe639ff179db919c211f0dbb))
* **phlo-iceberg:** fix cache, add partition transforms, deduplicate catalog properties ([#272](https://github.com/phlohouse/phlo/issues/272)) ([1a9e3df](https://github.com/phlohouse/phlo/commit/1a9e3dfe44a1ea96ff3de85b86f313b991cdb446))
* remove stale package-specific artifacts ([#275](https://github.com/phlohouse/phlo/issues/275)) ([7df8aa1](https://github.com/phlohouse/phlo/commit/7df8aa1bbbba5aec84bdf606fcae6e50c80f6d61))
* skip release-please if tag already exists ([1780edc](https://github.com/phlohouse/phlo/commit/1780edcd65c8eda41a39a9903b6d824afa3fb3f9))
* stabilize workshop integration runtime ([#297](https://github.com/phlohouse/phlo/issues/297)) ([3b73d93](https://github.com/phlohouse/phlo/commit/3b73d93be94481fbe94a9010f60fb22716c40e4a))
* unify release publish automation ([#298](https://github.com/phlohouse/phlo/issues/298)) ([2532f0e](https://github.com/phlohouse/phlo/commit/2532f0e1aa6cf049792f3ce82f92ebb8d48b859e))


### Documentation

* update ([c6b5252](https://github.com/phlohouse/phlo/commit/c6b52526f9687b412402bcba76448a4671299122))

## [0.6.0](https://github.com/phlohouse/phlo/compare/v0.5.0...v0.6.0) (2026-03-01)


### Features

* add core async operation and hook primitives ([#262](https://github.com/phlohouse/phlo/issues/262)) ([85f06a1](https://github.com/phlohouse/phlo/commit/85f06a1a9da783c3bc7363b3c99a6092dd1a5b0d))
* add decorator contract metadata for schema contracts ([#259](https://github.com/phlohouse/phlo/issues/259)) ([92eb1bc](https://github.com/phlohouse/phlo/commit/92eb1bce35ec4f6c12a5b9af14337d2c0691f483))
* add Phlo-native contracts for schema migration scaffolding ([#258](https://github.com/phlohouse/phlo/issues/258)) ([5c539ad](https://github.com/phlohouse/phlo/commit/5c539adf4cc2503b6cbe930699e5fa10d5ff9086))
* **discovery:** emit discovery observability lifecycle signals ([#234](https://github.com/phlohouse/phlo/issues/234)) ([#247](https://github.com/phlohouse/phlo/issues/247)) ([6747f71](https://github.com/phlohouse/phlo/commit/6747f7107e5dc46b6156f8d65994308673799f1e))
* expand TableStore protocol and add governance primitives ([#252](https://github.com/phlohouse/phlo/issues/252)) ([23d361d](https://github.com/phlohouse/phlo/commit/23d361d3fcd83debf9964e76f2025065869fb1e9))
* implement data migration CLI and contract-based scaffolding ([#261](https://github.com/phlohouse/phlo/issues/261)) ([18ea5c5](https://github.com/phlohouse/phlo/commit/18ea5c551adfe21e1b652e4a27cc6b8142b6e416))
* schema migration core primitives, providers, and CLI ([#253](https://github.com/phlohouse/phlo/issues/253)) ([c57bd3c](https://github.com/phlohouse/phlo/commit/c57bd3c7fcc28f19e9423bd4abcf7a2fb6b3a652))


### Bug Fixes

* add service discovery cache refresh/invalidation API ([#218](https://github.com/phlohouse/phlo/issues/218)) ([3c9a03c](https://github.com/phlohouse/phlo/commit/3c9a03c7c974eac14b0fba43b4746c7e4878560d))
* **ci:** skip release-please on release commits ([f94a710](https://github.com/phlohouse/phlo/commit/f94a7109c4cde86975a0d52f5ba019bb0a76b820))
* **cli:** improve services list error ux ([#216](https://github.com/phlohouse/phlo/issues/216)) ([d1ce2a6](https://github.com/phlohouse/phlo/commit/d1ce2a640daab0a5bb1bebc0fc49fcd40906ba12))
* honor plugins_auto_discover precedence ([#207](https://github.com/phlohouse/phlo/issues/207)) ([#220](https://github.com/phlohouse/phlo/issues/220)) ([f2e426b](https://github.com/phlohouse/phlo/commit/f2e426bf8f0f91db47c69cd443c24a7c2b68f64b))
* **plugins:** enforce safe teardown cleanup for [#232](https://github.com/phlohouse/phlo/issues/232) ([#240](https://github.com/phlohouse/phlo/issues/240)) ([a1bff6c](https://github.com/phlohouse/phlo/commit/a1bff6cdcd81fb5209f6d68e1e335038e2893167))
* **plugins:** invoke lifecycle hooks in discovery flow ([#206](https://github.com/phlohouse/phlo/issues/206)) ([#221](https://github.com/phlohouse/phlo/issues/221)) ([7bc5763](https://github.com/phlohouse/phlo/commit/7bc57632b556fede92eb3a3e32b2b67ded25f26e))
* **services:** clear disabled state when re-adding service ([#205](https://github.com/phlohouse/phlo/issues/205)) ([#217](https://github.com/phlohouse/phlo/issues/217)) ([fda2d67](https://github.com/phlohouse/phlo/commit/fda2d672a07e23daccbf053d904937f1235bf944))
* **services:** fail fast on invalid --profile in start ([#219](https://github.com/phlohouse/phlo/issues/219)) ([b57ea51](https://github.com/phlohouse/phlo/commit/b57ea513f30655041cb557f886a9260120038356))
* **services:** normalize enabled/disabled config lists ([#231](https://github.com/phlohouse/phlo/issues/231)) ([#242](https://github.com/phlohouse/phlo/issues/242)) ([257a8fb](https://github.com/phlohouse/phlo/commit/257a8fb44c86def344c1df7d6e7578abd8420373))
* stabilize dev package loading and logging compatibility ([594b8f7](https://github.com/phlohouse/phlo/commit/594b8f7d97cd7f16b6d3452c9eb53a311a3bb6b2))


### Performance Improvements

* add discovery and registry micro-benchmarks ([#237](https://github.com/phlohouse/phlo/issues/237)) ([#249](https://github.com/phlohouse/phlo/issues/249)) ([c843767](https://github.com/phlohouse/phlo/commit/c843767bc683b1564718b668962c251e28428874))


### Documentation

* **blog:** add data engineering fundamentals series ([#251](https://github.com/phlohouse/phlo/issues/251)) ([f7c9fda](https://github.com/phlohouse/phlo/commit/f7c9fda8e7a46094ea11f0a4c56bafef1c4ebef4))
* retire legacy blog and add data migration docs ([#263](https://github.com/phlohouse/phlo/issues/263)) ([53ff747](https://github.com/phlohouse/phlo/commit/53ff747bc969d581d8f8388f2c665adc72230284))
* sync core behavior docs for services and discovery ([#227](https://github.com/phlohouse/phlo/issues/227)) ([#241](https://github.com/phlohouse/phlo/issues/241)) ([e2a2e4d](https://github.com/phlohouse/phlo/commit/e2a2e4d9b59be391b8f5e26712b14c4a35bd0001))

## [0.5.0](https://github.com/phlohouse/phlo/compare/v0.4.0...v0.5.0) (2026-02-18)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([5a7af3d](https://github.com/phlohouse/phlo/commit/5a7af3d241588602d09b6952a230bd89c7a060ce))
* add audit documentation files ([#23](https://github.com/phlohouse/phlo/issues/23)) ([714ff32](https://github.com/phlohouse/phlo/commit/714ff323f8982119397fb7935f0434f9a64b30a6))
* add automatic dbt transform discovery to framework ([d2e25c3](https://github.com/phlohouse/phlo/commit/d2e25c3908666c8f6dbce8c8e106a413ce927461))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([ef8e8bf](https://github.com/phlohouse/phlo/commit/ef8e8bff620e435e97d51aac483460c38053b8cd))
* add configurable merge strategies ([ecbf06c](https://github.com/phlohouse/phlo/commit/ecbf06c1a721968e32aeaf9cdcf869ea18132547))
* add docker services management and fix materialize command ([c2f2066](https://github.com/phlohouse/phlo/commit/c2f206604996c1dc7a53f0b2eb53668085d8f33e))
* add GitHub data ingestion and improve asset naming ([8107b9d](https://github.com/phlohouse/phlo/commit/8107b9df9ad3823a3c995379380145423c3dfb6e))
* add github-stats phlo example ([d95db6a](https://github.com/phlohouse/phlo/commit/d95db6a4399310cc92a2c9dc6bbd3febd7792d15))
* add hook bus and update plugins to use them ([#111](https://github.com/phlohouse/phlo/issues/111)) ([e40d438](https://github.com/phlohouse/phlo/commit/e40d438f76318e3cf012aabead9828797b776568))
* add infrastructure configuration to phlo.yaml ([85bba8c](https://github.com/phlohouse/phlo/commit/85bba8c48b2e2dc8df4f0993032113fdb638d863))
* add Nessie branching support and auto dbt compile ([4ed09b8](https://github.com/phlohouse/phlo/commit/4ed09b8790e719edcd27e071c6f4751fc03d95d9))
* add NessieResource and auto-init branches on startup ([319c14b](https://github.com/phlohouse/phlo/commit/319c14bf533e31107e1529255a471cbe2d6b48a5))
* add OpenMetadata data catalog integration ([#18](https://github.com/phlohouse/phlo/issues/18)) ([b3ee351](https://github.com/phlohouse/phlo/commit/b3ee3518490289a3ce967f7e9887d466f4acf960))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/phlohouse/phlo/issues/19)) ([de15213](https://github.com/phlohouse/phlo/commit/de1521386ea0a6dccd22dc2f35cec40720a712ef))
* add PhloSchema base class and dbt model Pandera generation ([dbef335](https://github.com/phlohouse/phlo/commit/dbef33549b7d8d35f37f64893778ce644bf2167b))
* add proper kind icons for assets in Dagster UI ([b4da599](https://github.com/phlohouse/phlo/commit/b4da5999fb2d42f0708118714eb4ecd75f0c625a))
* add Pydantic validation for asset outputs ([#7](https://github.com/phlohouse/phlo/issues/7)) ([bb16d99](https://github.com/phlohouse/phlo/commit/bb16d99b28b559a5a3a8388818ad08ef70a322e2))
* add sqruff linting tool ([#24](https://github.com/phlohouse/phlo/issues/24)) ([8e1f88f](https://github.com/phlohouse/phlo/commit/8e1f88f572bf557e32eeda701f0f4dfd75903b67))
* add Trino driver to Superset image ([96d18c4](https://github.com/phlohouse/phlo/commit/96d18c454d5cb07cc8d523a555c1a3ce238c812b))
* added a dedicated image for the hub UI  ([#3](https://github.com/phlohouse/phlo/issues/3)) ([5a4458f](https://github.com/phlohouse/phlo/commit/5a4458fd0b9b4aaaa391ac6c879003892db16c00))
* advanced reconciliation checks ([#128](https://github.com/phlohouse/phlo/issues/128)) ([7f998c0](https://github.com/phlohouse/phlo/commit/7f998c0b512cf583cb27dce9586b68431854faee))
* airbyte service ([681093b](https://github.com/phlohouse/phlo/commit/681093b128aaaafe022464558355f9c03e92ec7c))
* **api:** implement API layer automation per spec 007 ([95c1f99](https://github.com/phlohouse/phlo/commit/95c1f99a720f7fceee0551cffc5c977e847df79a))
* auto-configure services for plug-and-play installation ([#119](https://github.com/phlohouse/phlo/issues/119)) ([d553c9a](https://github.com/phlohouse/phlo/commit/d553c9a010641a35b26886734ba325eb01477048))
* auto-publish dbt marts to Postgres for BI ([d495e8c](https://github.com/phlohouse/phlo/commit/d495e8c7017c72e9f85f91f18fef1b12ce6600b3))
* blog posts ([42742c2](https://github.com/phlohouse/phlo/commit/42742c29d60e815bfe1e5f56cee9973f94bb1655))
* **catalog:** implement OpenMetadata integration per spec 009 ([1cbd8ac](https://github.com/phlohouse/phlo/commit/1cbd8ac0fc651b26525054dd4655558d55466921))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/phlohouse/phlo/issues/6)) ([2058b4e](https://github.com/phlohouse/phlo/commit/2058b4ec51e69b94989b3dff8bd19d2cc90b9cb1))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/phlohouse/phlo/issues/70)) ([006c272](https://github.com/phlohouse/phlo/commit/006c272d3d115cb2ed0db80d2ab590c1871b5a5e))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/phlohouse/phlo/issues/96)) ([dcdea71](https://github.com/phlohouse/phlo/commit/dcdea714341a8c9afa3fa15abe4bacfae38017e6))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/phlohouse/phlo/issues/78)) ([27f6b92](https://github.com/phlohouse/phlo/commit/27f6b92efcc8010a71d880d6d29a997a2272b0f4))
* **cli:** implement CLI commands per spec 002 ([58633d0](https://github.com/phlohouse/phlo/commit/58633d00e1873ddd51e4ff6ebded1bbe63839a46))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([a650563](https://github.com/phlohouse/phlo/commit/a65056366524c06b867b5da321160497b449fa98))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/phlohouse/phlo/issues/72)) ([3481ea2](https://github.com/phlohouse/phlo/commit/3481ea2c9664b26c4630d4880afa855c0b16f930))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/phlohouse/phlo/issues/66)) ([49751f8](https://github.com/phlohouse/phlo/commit/49751f8e5abf3f19a256aa3f09c869b8ff755c8b))
* datahub ([4b73c88](https://github.com/phlohouse/phlo/commit/4b73c88ae2d1fe203ed2ccf554d2bc11944dd5d4))
* datahub ([5690b40](https://github.com/phlohouse/phlo/commit/5690b4022cf32ecdae3b0db7213b30aa2717536c))
* docs ([d5c7d11](https://github.com/phlohouse/phlo/commit/d5c7d1129496a57566faaa5c98f7cdbf8e537322))
* docs ([00ca3fb](https://github.com/phlohouse/phlo/commit/00ca3fbf763a4b6b86ab45b6e6e8f97256b6fc57))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/phlohouse/phlo/issues/8)) ([52e68e8](https://github.com/phlohouse/phlo/commit/52e68e86530768b1cf63518d3e65ea28e1653457))
* great expectations ([943f40e](https://github.com/phlohouse/phlo/commit/943f40e946b6b3815f688add521178e3873296b5))
* hub ([#1](https://github.com/phlohouse/phlo/issues/1)) ([085f49a](https://github.com/phlohouse/phlo/commit/085f49ac25bc41beb9b000450b99e6e1569d94c7))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/phlohouse/phlo/issues/118)) ([8eab4e6](https://github.com/phlohouse/phlo/commit/8eab4e64499070d3886cf135821ab2676473ab5c))
* **iceberg:** add maintenance observability ([#127](https://github.com/phlohouse/phlo/issues/127)) ([de4d0e2](https://github.com/phlohouse/phlo/commit/de4d0e204317d55a272e1378eef8d2ae4c8faa77))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/phlohouse/phlo/issues/11)) ([9f15937](https://github.com/phlohouse/phlo/commit/9f159373590576fd44843a604e90d884374677a6))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/phlohouse/phlo/issues/17)) ([55a5d3e](https://github.com/phlohouse/phlo/commit/55a5d3e42c3dd39d91efba29d9eb8855988a9e1c))
* implement plug-and-play capability model across packages ([#201](https://github.com/phlohouse/phlo/issues/201)) ([4b4cab0](https://github.com/phlohouse/phlo/commit/4b4cab03d0b737507f7c1abec08bfcd94b0a1c10))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/phlohouse/phlo/issues/87)) ([0188d12](https://github.com/phlohouse/phlo/commit/0188d12deceb037f15cfd9864f88b48564383403))
* **ingestion:** auto-inject metadata columns into ingested data ([564f99a](https://github.com/phlohouse/phlo/commit/564f99a9f84473d37a1624f76a753328ee8e4d80))
* initial refactor ([#20](https://github.com/phlohouse/phlo/issues/20)) ([992fa9e](https://github.com/phlohouse/phlo/commit/992fa9e1b517d9fe2dea17c81034aac072003618))
* introduce capability primitives and orchestrator adapters ([#150](https://github.com/phlohouse/phlo/issues/150)) ([d04c8c7](https://github.com/phlohouse/phlo/commit/d04c8c7e3685b0067c19a20fe5ce5aa3c22f1fb7))
* introduce golden-path e2e workflow test ([#132](https://github.com/phlohouse/phlo/issues/132)) ([ab165b4](https://github.com/phlohouse/phlo/commit/ab165b46d581f01cce235cbbf9fd644e02297a3c))
* limit datetime coercion ([#60](https://github.com/phlohouse/phlo/issues/60)) ([e043490](https://github.com/phlohouse/phlo/commit/e043490c735d563444d10cf34748e2b20a668b9c))
* **logging:** logging improvements ([#149](https://github.com/phlohouse/phlo/issues/149)) ([b35400d](https://github.com/phlohouse/phlo/commit/b35400dcf6e69fafc46fd82309aed0d426b482ea))
* logo ([18e045a](https://github.com/phlohouse/phlo/commit/18e045a65359c2415476d779e857cda58d37ff3d))
* make check ([#133](https://github.com/phlohouse/phlo/issues/133)) ([86ddbf7](https://github.com/phlohouse/phlo/commit/86ddbf797b7a036b2b9a17355329373e658572d3))
* marquez ([6fd0511](https://github.com/phlohouse/phlo/commit/6fd0511d0413b2594acfd19d33444cb3e9a125c2))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/phlohouse/phlo/issues/120)) ([2451b24](https://github.com/phlohouse/phlo/commit/2451b24d9a3ccb8d00de1c9ec883b2434a5d4893))
* migrate to asset-based Dagster architecture with Airbyte integration ([44f8014](https://github.com/phlohouse/phlo/commit/44f8014cded475584b2c9948fe15935ac33f1aad))
* move dbt project under workflows ([#146](https://github.com/phlohouse/phlo/issues/146)) ([abe886d](https://github.com/phlohouse/phlo/commit/abe886db31525ce5cb8de9083ad759841081c077))
* nightscout airbyte ([02ccfd6](https://github.com/phlohouse/phlo/commit/02ccfd65b3911254c771731ef9ad92434ac7c82f))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([de3f44f](https://github.com/phlohouse/phlo/commit/de3f44fb16d82ea061e029844d11c7e29866af09))
* Observatory as core with plugin DX improvements ([#99](https://github.com/phlohouse/phlo/issues/99)) ([d881b73](https://github.com/phlohouse/phlo/commit/d881b7300c41df076fe4070db0f2c14a384ea484))
* observatory extensions ([#161](https://github.com/phlohouse/phlo/issues/161)) ([638d83f](https://github.com/phlohouse/phlo/commit/638d83f8bf0868ca5f05ac64fd6718497332d2b2))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/phlohouse/phlo/issues/79)) ([dc6d469](https://github.com/phlohouse/phlo/commit/dc6d469ee86e917e8ecc156f9be3fa82c2c9f4cf))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/phlohouse/phlo/issues/91)) ([8a9bb8f](https://github.com/phlohouse/phlo/commit/8a9bb8f6aa88eb852f3810b90b00fa9bb7ca0001))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/phlohouse/phlo/issues/94)) ([b38d02a](https://github.com/phlohouse/phlo/commit/b38d02a1e75e4d9bb724c6f4c9b976ef92448d96))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/phlohouse/phlo/issues/90)) ([ad81680](https://github.com/phlohouse/phlo/commit/ad81680cb82ad033ff4ba9381fab6ab678645e85))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/phlohouse/phlo/issues/88)) ([319280d](https://github.com/phlohouse/phlo/commit/319280d0e10e9cd0ccbf0a7b4255f9dad74f86f1))
* **observatory:** add server-side metadata caching ([#84](https://github.com/phlohouse/phlo/issues/84)) ([0caed77](https://github.com/phlohouse/phlo/commit/0caed77f4bd94459d6ec46be230d78f7bb75c335))
* **observatory:** add structured logging with Pino ([#93](https://github.com/phlohouse/phlo/issues/93)) ([b82534d](https://github.com/phlohouse/phlo/commit/b82534d55b646544d00679ed23a7e3ebe322019c))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/phlohouse/phlo/issues/86)) ([ad53974](https://github.com/phlohouse/phlo/commit/ad53974567e311a3580f4bd2b0011cc6be604b84))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/phlohouse/phlo/issues/83)) ([c12366f](https://github.com/phlohouse/phlo/commit/c12366f51c439ef33c4730752f41f6e060084a76))
* **observatory:** implement quality endpoints ([#74](https://github.com/phlohouse/phlo/issues/74)) ([0a19668](https://github.com/phlohouse/phlo/commit/0a1966868d531e33f7b9dfd79d0e1100e98cef1e))
* **observatory:** Initial Implementation ([#52](https://github.com/phlohouse/phlo/issues/52)) ([5f54eaf](https://github.com/phlohouse/phlo/commit/5f54eaf1702bb6116f98aca481da3adcb33afe21))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/phlohouse/phlo/issues/82)) ([3b8e2c5](https://github.com/phlohouse/phlo/commit/3b8e2c5d6397f13b6df47aa3ed78cf22e7f2e403))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/phlohouse/phlo/issues/77)) ([487d241](https://github.com/phlohouse/phlo/commit/487d241cbe69372bb7e67af01cfddabb462816d5))
* **observatory:** quality center drilldown ([#75](https://github.com/phlohouse/phlo/issues/75)) ([bfe1c16](https://github.com/phlohouse/phlo/commit/bfe1c163bcef7b9a74645414b4a9aeef9d465e30))
* **observatory:** settings and query guardrails ([#81](https://github.com/phlohouse/phlo/issues/81)) ([0fef4e5](https://github.com/phlohouse/phlo/commit/0fef4e530a91b7a1ec359e53952e5d2256ec611d))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/phlohouse/phlo/issues/85)) ([e109015](https://github.com/phlohouse/phlo/commit/e109015b74ce8176aef235bf7e5392d0465a5e2c))
* openmetadata dbt ([41cc345](https://github.com/phlohouse/phlo/commit/41cc3450e9ecc9be83e23892c564d2e90d700104))
* partition-scoped checks + failure sampling ([#63](https://github.com/phlohouse/phlo/issues/63)) ([78b7eaf](https://github.com/phlohouse/phlo/commit/78b7eaff8e55e4c1bb2df8c7f2b7f3ef8f548b20))
* PatternCheck and Github helpers ([7668dae](https://github.com/phlohouse/phlo/commit/7668dae67aae6d548f00ff8e866141a1ff46e1d2))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/phlohouse/phlo/issues/98)) ([86b2ec8](https://github.com/phlohouse/phlo/commit/86b2ec83cfdca9b986ef754ee8d5710f88235164))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([a519d4a](https://github.com/phlohouse/phlo/commit/a519d4ae1b919c4c7bd3362973ac0e4e271b25fc))
* publish to postgres ([fb8337b](https://github.com/phlohouse/phlo/commit/fb8337bed3fb437c65e911f5a3702339aa98e0ab))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/phlohouse/phlo/issues/89)) ([372fbe8](https://github.com/phlohouse/phlo/commit/372fbe877cf3582fe8db95e54c91220bd1aa8475))
* **quality:** check naming + metadata contract ([#57](https://github.com/phlohouse/phlo/issues/57)) ([c0a5f9a](https://github.com/phlohouse/phlo/commit/c0a5f9ab7007b4b66883ec68833f36c4cb96bbcd))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/phlohouse/phlo/issues/73)) ([39185fb](https://github.com/phlohouse/phlo/commit/39185fb64f50205ec3332caab2afc23fb96fc5d4))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([94a919d](https://github.com/phlohouse/phlo/commit/94a919da88c6e5be8b544789fe14ea9d1d319f47))
* refactor to dlt and partitions ([#12](https://github.com/phlohouse/phlo/issues/12)) ([d5872a6](https://github.com/phlohouse/phlo/commit/d5872a6a709031377d31ebd6ada55b239ce822e2))
* register phlo-api service plugin ([#121](https://github.com/phlohouse/phlo/issues/121)) ([a80cd05](https://github.com/phlohouse/phlo/commit/a80cd0557188fada1df9ec28abc24df373d919e8))
* **schemas:** add Trino-to-Pandas type mapping utilities ([a451ddb](https://github.com/phlohouse/phlo/commit/a451ddbdde1746e6b6a25a9f629c01e9b6953468))
* **security:** add enterprise security configuration options ([#117](https://github.com/phlohouse/phlo/issues/117)) ([113e7a3](https://github.com/phlohouse/phlo/commit/113e7a3091f5be87faa5818251b65ae39f15b2c4))
* standardise env config and add env export ([#130](https://github.com/phlohouse/phlo/issues/130)) ([1161154](https://github.com/phlohouse/phlo/commit/1161154f7a414aa6facd0bbfeeb5ffe3d2cdbb68))
* TanStack Table migration ([#80](https://github.com/phlohouse/phlo/issues/80)) ([6065af0](https://github.com/phlohouse/phlo/commit/6065af0aafee550b47dd47161b1959db9307bebe))
* **testing:** implement testing infrastructure per spec 001 ([a0caba9](https://github.com/phlohouse/phlo/commit/a0caba9a195439972f5ce921ccec900903531141))
* **test:** integration tests ([#126](https://github.com/phlohouse/phlo/issues/126)) ([8fde907](https://github.com/phlohouse/phlo/commit/8fde907f3f02655e93ac82bdc56f7cccf41cb148))
* trino password ([dbdad69](https://github.com/phlohouse/phlo/commit/dbdad692ba913530b2ff59924717e7544b1becac))
* updates ([7ac003f](https://github.com/phlohouse/phlo/commit/7ac003f5d36648c8f002352b13779327c23aaab1))
* updates ([8410e7f](https://github.com/phlohouse/phlo/commit/8410e7ffb775572e08a63f4c788b958603a04cc1))
* **validate:** warn when partition_date is declared but unused ([0b14e81](https://github.com/phlohouse/phlo/commit/0b14e815f803673c7c8e17affb78727686ef8890))
* warn vs blocking severity policy ([#62](https://github.com/phlohouse/phlo/issues/62)) ([f2080c7](https://github.com/phlohouse/phlo/commit/f2080c71ca90d7e4ee39173a1cc5656ad6ad10dc))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([29c8ae4](https://github.com/phlohouse/phlo/commit/29c8ae486c059699d8ad3002947a644e8e744bfb))
* add column reordering before schema casting in merge_to_table ([4b3f9ca](https://github.com/phlohouse/phlo/commit/4b3f9caf90375141173913ba97120de7dd43e6b2))
* add contents:read permission for checkout ([1083cac](https://github.com/phlohouse/phlo/commit/1083cac5847490896a39f948bd3a265cabe6fb7a))
* add per-file ignores and skip dbt-dependent tests in CI ([b7bb360](https://github.com/phlohouse/phlo/commit/b7bb3603f1a4e9b4cc0f1ea1054adf3b80acafe3))
* asset checks ([46b1f1f](https://github.com/phlohouse/phlo/commit/46b1f1f41d525895f1b6a529e21c811a1e9814f1))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/phlohouse/phlo/issues/16)) ([d690c23](https://github.com/phlohouse/phlo/commit/d690c23674b12a520abced719e93f10b9642c410))
* correct merge_config parameter in ingestion workflows ([e059452](https://github.com/phlohouse/phlo/commit/e059452bc2a9f233d2b4757bb6bdec3cd2c00b57))
* correct readme.md case to README.md in pyproject.toml ([bf6968d](https://github.com/phlohouse/phlo/commit/bf6968d4d751bf1e061ecdbbbddc6e36748972f1))
* dbt transforms for glucose-platform example ([ecbf499](https://github.com/phlohouse/phlo/commit/ecbf49939e366af3d344d1c9c6a7872c662e5b18))
* **dbt:** ensure translator description is always string ([#56](https://github.com/phlohouse/phlo/issues/56)) ([80e8000](https://github.com/phlohouse/phlo/commit/80e80005e3808335104b4ec736afbb2d6a6348a0))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/phlohouse/phlo/issues/38)) ([790895a](https://github.com/phlohouse/phlo/commit/790895afeec99eb9f416dd70ffa9f6c5896dc7a3))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/phlohouse/phlo/issues/50)) ([759f8ff](https://github.com/phlohouse/phlo/commit/759f8ff956c63fd6642b6514b9f1665cdd2556ce))
* **deps:** update observatory-js ([#115](https://github.com/phlohouse/phlo/issues/115)) ([f0d7bd1](https://github.com/phlohouse/phlo/commit/f0d7bd156382db63b60fa2ffcf5e979ca90e081e))
* **deps:** update observatory-js ([#154](https://github.com/phlohouse/phlo/issues/154)) ([d9bb1cf](https://github.com/phlohouse/phlo/commit/d9bb1cff10827253e2af1e7f2276cd27be6287bd))
* docker exec working directory and volume mount configuration ([09b9f5c](https://github.com/phlohouse/phlo/commit/09b9f5c995650ef7de279c51664c342780ec41ed))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/phlohouse/phlo/issues/2)) ([e4c5c92](https://github.com/phlohouse/phlo/commit/e4c5c926030581c5f4aa5276bc4c28309ea25fab))
* fix exports and remove print() ([#67](https://github.com/phlohouse/phlo/issues/67)) ([9a6f6f5](https://github.com/phlohouse/phlo/commit/9a6f6f5d3568688362132cc8de412ff5b9eb3838))
* fixes ([a7ac3e2](https://github.com/phlohouse/phlo/commit/a7ac3e216927d97d07caf3c21203d925fbf58733))
* glucose demo ([ae5a9b9](https://github.com/phlohouse/phlo/commit/ae5a9b9ee3e5fe36384047db020d99521877e36e))
* handle ValueError in arrow table casting ([812262c](https://github.com/phlohouse/phlo/commit/812262c00669440c1f39f848d1c28dc990bcf4ef))
* harden runtime service and CLI reliability ([#184](https://github.com/phlohouse/phlo/issues/184)) ([9677ef6](https://github.com/phlohouse/phlo/commit/9677ef651f9e7383d69df0e44b414fed3f08f95c))
* **iceberg:** stabilize integration endpoint resolution ([#189](https://github.com/phlohouse/phlo/issues/189)) ([c74d826](https://github.com/phlohouse/phlo/commit/c74d8264f4706b842088bc92f17120c147e14ae3))
* ignore test_quality.py in CI (imports non-existent module) ([9a832b2](https://github.com/phlohouse/phlo/commit/9a832b23f1a53fc97230fc7e48049abf4935c1af))
* import DbtCliResource at module level for type resolution ([ec27f73](https://github.com/phlohouse/phlo/commit/ec27f733be03fe6c3b7129955de871244a1e18fc))
* improve Nessie sensors and apply ruff formatting ([1b69ce2](https://github.com/phlohouse/phlo/commit/1b69ce2ddb2795977e64495d7336d175b25e5fa0))
* linting and type checking issues ([#9](https://github.com/phlohouse/phlo/issues/9)) ([0fc5d3f](https://github.com/phlohouse/phlo/commit/0fc5d3ffa283fc07d680c6988e231d0c0a6eb54e))
* make sure dbt compile is run ([7c81740](https://github.com/phlohouse/phlo/commit/7c81740cf7be172f72c1a5d00a171e4ecdeedba8))
* mark more tests as integration and format code ([836e107](https://github.com/phlohouse/phlo/commit/836e10733ee3924fc2e047e9ca8b90bdc1f7038f))
* **metrics:** replace placeholder runtime collector logic ([#190](https://github.com/phlohouse/phlo/issues/190)) ([32b5278](https://github.com/phlohouse/phlo/commit/32b5278dbff4910f510cd00206e8f3aa59969d03))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/phlohouse/phlo/issues/92)) ([69e6582](https://github.com/phlohouse/phlo/commit/69e65821f081063857bcad6475a0f1e0fc879325))
* **observatory:** cache plugin registry responses ([00f862b](https://github.com/phlohouse/phlo/commit/00f862b6d201b8fe83c5e3754d14028c0257d62d))
* **observatory:** harden service discovery and plugins fallback ([52858a1](https://github.com/phlohouse/phlo/commit/52858a14f3ae7ede4d03f35568307363a5eeab2e))
* openlineage ([9defd1d](https://github.com/phlohouse/phlo/commit/9defd1d8cda769234fc1ee00bff1e9865e4928fc))
* openmetadata trino ([ad8b506](https://github.com/phlohouse/phlo/commit/ad8b5065d692d318749d0fbe3f85c69d966d55b5))
* ports and datasource ([6bb90ac](https://github.com/phlohouse/phlo/commit/6bb90ac523535d574656fbc924c4ca9eede0e390))
* postgres publish for marts and schema alignment ([4c21a79](https://github.com/phlohouse/phlo/commit/4c21a7914443a28a3e4285f5a2704ca583777907))
* quality/test behavior and observatory settings typing ([#179](https://github.com/phlohouse/phlo/issues/179)) ([4fbe108](https://github.com/phlohouse/phlo/commit/4fbe1087fb908dbbebd87c0980a3eab291afbf66))
* remove GitHub models from glucose-platform example ([06a2c17](https://github.com/phlohouse/phlo/commit/06a2c17b1e7262d83c853a1058f9a8a75e3ff629))
* remove type hint from dbt_assets to avoid annotation resolution ([b0f75eb](https://github.com/phlohouse/phlo/commit/b0f75ebc6ba59f4ed2598008670e92ffbed3537d))
* repair 12 failing unit tests ([198fa1d](https://github.com/phlohouse/phlo/commit/198fa1dbcdbab898a5e269d701eac4704ec9c4ff))
* resolve Generator type annotation error in dbt discovery ([24b54a3](https://github.com/phlohouse/phlo/commit/24b54a3e399e1457cff37ff6f5faa82663458431))
* resolve lint errors for CI ([ed4dc9e](https://github.com/phlohouse/phlo/commit/ed4dc9e5b80f0e2e288af4097791b04148b99287))
* resolve type-check and sql-lint errors ([088d6f0](https://github.com/phlohouse/phlo/commit/088d6f00b5edaaa8c957dff123ace17ebacbf7d8))
* stabilize release + runnable lakehouse/docs flow ([#171](https://github.com/phlohouse/phlo/issues/171)) ([a63b8bd](https://github.com/phlohouse/phlo/commit/a63b8bdac4629714397253679a3a0ce1523a345a))
* superset ([c322959](https://github.com/phlohouse/phlo/commit/c32295918ca05f6d40ff8951ee59b07bdb05d86a))
* superset setup ([adb9877](https://github.com/phlohouse/phlo/commit/adb98773666a7c960988a099e939638f957a5bca))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/phlohouse/phlo/issues/131)) ([7095974](https://github.com/phlohouse/phlo/commit/7095974f540edd029f838cd0fb2aafd40a86072a))
* update pyiceberg expression import from IsIn to In ([6dfbc2e](https://github.com/phlohouse/phlo/commit/6dfbc2e12dda798f369e0f2a2ea4ea7f1132f60b))
* use versioning prerelease for alpha releases ([7a007dc](https://github.com/phlohouse/phlo/commit/7a007dc1ff4c195e8b8b3945e8be46204e97b57d))


### Documentation

* add badges, update install to use uv/PyPI ([48bfd3c](https://github.com/phlohouse/phlo/commit/48bfd3c781764bed7917f651877a2ba57d29d83f))
* add comprehensive audit compliance review ([#27](https://github.com/phlohouse/phlo/issues/27)) ([0288819](https://github.com/phlohouse/phlo/commit/0288819f5d4503f66b635639eaa5d145b6d31616))
* add comprehensive documentation for all components ([442ff81](https://github.com/phlohouse/phlo/commit/442ff81d3322925829ea177dea0d5d98d15cb61c))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/phlohouse/phlo/issues/29)) ([79bffc0](https://github.com/phlohouse/phlo/commit/79bffc0b6db394ba6bcc663dc189012bf6feff5e))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/phlohouse/phlo/issues/28)) ([78847e5](https://github.com/phlohouse/phlo/commit/78847e5b82b1994aef4bb0530c051604cd21fcd3))
* add docs ([#199](https://github.com/phlohouse/phlo/issues/199)) ([ae70feb](https://github.com/phlohouse/phlo/commit/ae70feb812080524b92473daf133c1e8c925aa69))
* add google-style docstrings for root tests ([#198](https://github.com/phlohouse/phlo/issues/198)) ([89f2827](https://github.com/phlohouse/phlo/commit/89f2827c640094bbc53332841b27e17de1d9d21a))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/phlohouse/phlo/issues/10)) ([1bfcd4c](https://github.com/phlohouse/phlo/commit/1bfcd4cca03318a5804244f8f72596f25a99baea))
* **adr:** add retrospective decisions ([#76](https://github.com/phlohouse/phlo/issues/76)) ([7443662](https://github.com/phlohouse/phlo/commit/744366221251080b5cc86add90c4069ce27c7f7a))
* align docs with current CLI and plugin entry points ([#195](https://github.com/phlohouse/phlo/issues/195)) ([e9e460d](https://github.com/phlohouse/phlo/commit/e9e460d9abcf5f1cc8cd29da64d046e8c5d33cb3))
* **blog:** humanise writing style across blog series ([#178](https://github.com/phlohouse/phlo/issues/178)) ([59498c0](https://github.com/phlohouse/phlo/commit/59498c0a4548882bf526d1994ba0be3d8cf112e6))
* **blog:** updates ([#163](https://github.com/phlohouse/phlo/issues/163)) ([4b4f54f](https://github.com/phlohouse/phlo/commit/4b4f54f1f6688ed7c6f93defa5418f31cfc3f7c0))
* clean quickstart and blog structure updates ([#187](https://github.com/phlohouse/phlo/issues/187)) ([9b1814f](https://github.com/phlohouse/phlo/commit/9b1814f259c0099a4ad7ceda45764dc173137059))
* clean up and reorganize documentation ([ace7660](https://github.com/phlohouse/phlo/commit/ace76603c3c2a164577814a6cf17eec347e7cd2f))
* comprehensive usability audit with recommendations ([#22](https://github.com/phlohouse/phlo/issues/22)) ([c9c7d10](https://github.com/phlohouse/phlo/commit/c9c7d105091a30e92d6bd46b20b494e1bc2a1146))
* create comprehensive quality checks catalog ([#155](https://github.com/phlohouse/phlo/issues/155)) ([0782207](https://github.com/phlohouse/phlo/commit/078220744a0c9ab7087b545aa0a49297227743ab))
* document dbt-to-Pandera schema generation feature ([#156](https://github.com/phlohouse/phlo/issues/156)) ([33fcdda](https://github.com/phlohouse/phlo/commit/33fcdda4f9edd4bcd295e112c3b8231eda0eecb7))
* **examples:** add complete test examples using phlo.testing fixtures ([6b68652](https://github.com/phlohouse/phlo/commit/6b68652247838d282b00e81d5416f63fda5a085b))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/phlohouse/phlo/issues/15)) ([2a9a179](https://github.com/phlohouse/phlo/commit/2a9a17909ce02fa17579494e07cac53ae3ae1d3f))
* fold in work-style, git safety, build/test, and tools guidance ([99110ac](https://github.com/phlohouse/phlo/commit/99110acb280a879460182995a373859cc9dda40f))
* refactor README to follow best practices ([#25](https://github.com/phlohouse/phlo/issues/25)) ([4a7b4d5](https://github.com/phlohouse/phlo/commit/4a7b4d58ac89ed69e9a918d951b242c86f059fa9))
* refresh AGENTS guidance ([#144](https://github.com/phlohouse/phlo/issues/144)) ([05b8684](https://github.com/phlohouse/phlo/commit/05b8684b4f56c2516af73a4311f08d1194ff85c1))
* remove license badge ([9e02626](https://github.com/phlohouse/phlo/commit/9e0262616c5b3166fedc843055706041e80cdd83))
* reorganize documentation into logical directory structure ([#26](https://github.com/phlohouse/phlo/issues/26)) ([b921510](https://github.com/phlohouse/phlo/commit/b921510919d6c4d054a4f8bdc616275246c92575))
* simplify README and move planning docs to specs/ ([9b46f4a](https://github.com/phlohouse/phlo/commit/9b46f4a41862902d86e125853cb7aa90174cbaa2))
* standardise google-style docstrings across codebase ([#197](https://github.com/phlohouse/phlo/issues/197)) ([fb362d3](https://github.com/phlohouse/phlo/commit/fb362d3207293e81961fa7ed815b4e30d2c3653b))
* update all documentation ([#129](https://github.com/phlohouse/phlo/issues/129)) ([b47f54e](https://github.com/phlohouse/phlo/commit/b47f54ed40c46045bcb0895a4f1f182c089d6862))
* update blog posts with correct Nessie branching and WAP pattern ([c1b4e2c](https://github.com/phlohouse/phlo/commit/c1b4e2c24953a9cb1d9a836aebbe44a948547a09))
* update blog posts with current examples ([#33](https://github.com/phlohouse/phlo/issues/33)) ([bca1f9d](https://github.com/phlohouse/phlo/commit/bca1f9d3f0cd48da3a65cce96fc79a0ba47a7a38))
* update documentation for pip installation and plugin system ([#108](https://github.com/phlohouse/phlo/issues/108)) ([ad47b1b](https://github.com/phlohouse/phlo/commit/ad47b1bee1d2b667550482def013126f7a051b57))


### Code Refactoring

* ([#13](https://github.com/phlohouse/phlo/issues/13)) ([163af69](https://github.com/phlohouse/phlo/commit/163af694f4d4e3727e54440fe37111e8a28db363))

## [0.4.0](https://github.com/phlohouse/phlo/compare/v0.3.2...v0.4.0) (2026-02-16)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([5a7af3d](https://github.com/phlohouse/phlo/commit/5a7af3d241588602d09b6952a230bd89c7a060ce))
* add audit documentation files ([#23](https://github.com/phlohouse/phlo/issues/23)) ([714ff32](https://github.com/phlohouse/phlo/commit/714ff323f8982119397fb7935f0434f9a64b30a6))
* add automatic dbt transform discovery to framework ([d2e25c3](https://github.com/phlohouse/phlo/commit/d2e25c3908666c8f6dbce8c8e106a413ce927461))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([ef8e8bf](https://github.com/phlohouse/phlo/commit/ef8e8bff620e435e97d51aac483460c38053b8cd))
* add configurable merge strategies ([ecbf06c](https://github.com/phlohouse/phlo/commit/ecbf06c1a721968e32aeaf9cdcf869ea18132547))
* add docker services management and fix materialize command ([c2f2066](https://github.com/phlohouse/phlo/commit/c2f206604996c1dc7a53f0b2eb53668085d8f33e))
* add GitHub data ingestion and improve asset naming ([8107b9d](https://github.com/phlohouse/phlo/commit/8107b9df9ad3823a3c995379380145423c3dfb6e))
* add github-stats phlo example ([d95db6a](https://github.com/phlohouse/phlo/commit/d95db6a4399310cc92a2c9dc6bbd3febd7792d15))
* add hook bus and update plugins to use them ([#111](https://github.com/phlohouse/phlo/issues/111)) ([e40d438](https://github.com/phlohouse/phlo/commit/e40d438f76318e3cf012aabead9828797b776568))
* add infrastructure configuration to phlo.yaml ([85bba8c](https://github.com/phlohouse/phlo/commit/85bba8c48b2e2dc8df4f0993032113fdb638d863))
* add Nessie branching support and auto dbt compile ([4ed09b8](https://github.com/phlohouse/phlo/commit/4ed09b8790e719edcd27e071c6f4751fc03d95d9))
* add NessieResource and auto-init branches on startup ([319c14b](https://github.com/phlohouse/phlo/commit/319c14bf533e31107e1529255a471cbe2d6b48a5))
* add OpenMetadata data catalog integration ([#18](https://github.com/phlohouse/phlo/issues/18)) ([b3ee351](https://github.com/phlohouse/phlo/commit/b3ee3518490289a3ce967f7e9887d466f4acf960))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/phlohouse/phlo/issues/19)) ([de15213](https://github.com/phlohouse/phlo/commit/de1521386ea0a6dccd22dc2f35cec40720a712ef))
* add PhloSchema base class and dbt model Pandera generation ([dbef335](https://github.com/phlohouse/phlo/commit/dbef33549b7d8d35f37f64893778ce644bf2167b))
* add proper kind icons for assets in Dagster UI ([b4da599](https://github.com/phlohouse/phlo/commit/b4da5999fb2d42f0708118714eb4ecd75f0c625a))
* add Pydantic validation for asset outputs ([#7](https://github.com/phlohouse/phlo/issues/7)) ([bb16d99](https://github.com/phlohouse/phlo/commit/bb16d99b28b559a5a3a8388818ad08ef70a322e2))
* add sqruff linting tool ([#24](https://github.com/phlohouse/phlo/issues/24)) ([8e1f88f](https://github.com/phlohouse/phlo/commit/8e1f88f572bf557e32eeda701f0f4dfd75903b67))
* add Trino driver to Superset image ([96d18c4](https://github.com/phlohouse/phlo/commit/96d18c454d5cb07cc8d523a555c1a3ce238c812b))
* added a dedicated image for the hub UI  ([#3](https://github.com/phlohouse/phlo/issues/3)) ([5a4458f](https://github.com/phlohouse/phlo/commit/5a4458fd0b9b4aaaa391ac6c879003892db16c00))
* advanced reconciliation checks ([#128](https://github.com/phlohouse/phlo/issues/128)) ([7f998c0](https://github.com/phlohouse/phlo/commit/7f998c0b512cf583cb27dce9586b68431854faee))
* airbyte service ([681093b](https://github.com/phlohouse/phlo/commit/681093b128aaaafe022464558355f9c03e92ec7c))
* **api:** implement API layer automation per spec 007 ([95c1f99](https://github.com/phlohouse/phlo/commit/95c1f99a720f7fceee0551cffc5c977e847df79a))
* auto-configure services for plug-and-play installation ([#119](https://github.com/phlohouse/phlo/issues/119)) ([d553c9a](https://github.com/phlohouse/phlo/commit/d553c9a010641a35b26886734ba325eb01477048))
* auto-publish dbt marts to Postgres for BI ([d495e8c](https://github.com/phlohouse/phlo/commit/d495e8c7017c72e9f85f91f18fef1b12ce6600b3))
* blog posts ([42742c2](https://github.com/phlohouse/phlo/commit/42742c29d60e815bfe1e5f56cee9973f94bb1655))
* **catalog:** implement OpenMetadata integration per spec 009 ([1cbd8ac](https://github.com/phlohouse/phlo/commit/1cbd8ac0fc651b26525054dd4655558d55466921))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/phlohouse/phlo/issues/6)) ([2058b4e](https://github.com/phlohouse/phlo/commit/2058b4ec51e69b94989b3dff8bd19d2cc90b9cb1))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/phlohouse/phlo/issues/70)) ([006c272](https://github.com/phlohouse/phlo/commit/006c272d3d115cb2ed0db80d2ab590c1871b5a5e))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/phlohouse/phlo/issues/96)) ([dcdea71](https://github.com/phlohouse/phlo/commit/dcdea714341a8c9afa3fa15abe4bacfae38017e6))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/phlohouse/phlo/issues/78)) ([27f6b92](https://github.com/phlohouse/phlo/commit/27f6b92efcc8010a71d880d6d29a997a2272b0f4))
* **cli:** implement CLI commands per spec 002 ([58633d0](https://github.com/phlohouse/phlo/commit/58633d00e1873ddd51e4ff6ebded1bbe63839a46))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([a650563](https://github.com/phlohouse/phlo/commit/a65056366524c06b867b5da321160497b449fa98))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/phlohouse/phlo/issues/72)) ([3481ea2](https://github.com/phlohouse/phlo/commit/3481ea2c9664b26c4630d4880afa855c0b16f930))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/phlohouse/phlo/issues/66)) ([49751f8](https://github.com/phlohouse/phlo/commit/49751f8e5abf3f19a256aa3f09c869b8ff755c8b))
* datahub ([4b73c88](https://github.com/phlohouse/phlo/commit/4b73c88ae2d1fe203ed2ccf554d2bc11944dd5d4))
* datahub ([5690b40](https://github.com/phlohouse/phlo/commit/5690b4022cf32ecdae3b0db7213b30aa2717536c))
* docs ([d5c7d11](https://github.com/phlohouse/phlo/commit/d5c7d1129496a57566faaa5c98f7cdbf8e537322))
* docs ([00ca3fb](https://github.com/phlohouse/phlo/commit/00ca3fbf763a4b6b86ab45b6e6e8f97256b6fc57))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/phlohouse/phlo/issues/8)) ([52e68e8](https://github.com/phlohouse/phlo/commit/52e68e86530768b1cf63518d3e65ea28e1653457))
* great expectations ([943f40e](https://github.com/phlohouse/phlo/commit/943f40e946b6b3815f688add521178e3873296b5))
* hub ([#1](https://github.com/phlohouse/phlo/issues/1)) ([085f49a](https://github.com/phlohouse/phlo/commit/085f49ac25bc41beb9b000450b99e6e1569d94c7))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/phlohouse/phlo/issues/118)) ([8eab4e6](https://github.com/phlohouse/phlo/commit/8eab4e64499070d3886cf135821ab2676473ab5c))
* **iceberg:** add maintenance observability ([#127](https://github.com/phlohouse/phlo/issues/127)) ([de4d0e2](https://github.com/phlohouse/phlo/commit/de4d0e204317d55a272e1378eef8d2ae4c8faa77))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/phlohouse/phlo/issues/11)) ([9f15937](https://github.com/phlohouse/phlo/commit/9f159373590576fd44843a604e90d884374677a6))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/phlohouse/phlo/issues/17)) ([55a5d3e](https://github.com/phlohouse/phlo/commit/55a5d3e42c3dd39d91efba29d9eb8855988a9e1c))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/phlohouse/phlo/issues/87)) ([0188d12](https://github.com/phlohouse/phlo/commit/0188d12deceb037f15cfd9864f88b48564383403))
* **ingestion:** auto-inject metadata columns into ingested data ([564f99a](https://github.com/phlohouse/phlo/commit/564f99a9f84473d37a1624f76a753328ee8e4d80))
* initial refactor ([#20](https://github.com/phlohouse/phlo/issues/20)) ([992fa9e](https://github.com/phlohouse/phlo/commit/992fa9e1b517d9fe2dea17c81034aac072003618))
* introduce capability primitives and orchestrator adapters ([#150](https://github.com/phlohouse/phlo/issues/150)) ([d04c8c7](https://github.com/phlohouse/phlo/commit/d04c8c7e3685b0067c19a20fe5ce5aa3c22f1fb7))
* introduce golden-path e2e workflow test ([#132](https://github.com/phlohouse/phlo/issues/132)) ([ab165b4](https://github.com/phlohouse/phlo/commit/ab165b46d581f01cce235cbbf9fd644e02297a3c))
* limit datetime coercion ([#60](https://github.com/phlohouse/phlo/issues/60)) ([e043490](https://github.com/phlohouse/phlo/commit/e043490c735d563444d10cf34748e2b20a668b9c))
* **logging:** logging improvements ([#149](https://github.com/phlohouse/phlo/issues/149)) ([b35400d](https://github.com/phlohouse/phlo/commit/b35400dcf6e69fafc46fd82309aed0d426b482ea))
* logo ([18e045a](https://github.com/phlohouse/phlo/commit/18e045a65359c2415476d779e857cda58d37ff3d))
* make check ([#133](https://github.com/phlohouse/phlo/issues/133)) ([86ddbf7](https://github.com/phlohouse/phlo/commit/86ddbf797b7a036b2b9a17355329373e658572d3))
* marquez ([6fd0511](https://github.com/phlohouse/phlo/commit/6fd0511d0413b2594acfd19d33444cb3e9a125c2))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/phlohouse/phlo/issues/120)) ([2451b24](https://github.com/phlohouse/phlo/commit/2451b24d9a3ccb8d00de1c9ec883b2434a5d4893))
* migrate to asset-based Dagster architecture with Airbyte integration ([44f8014](https://github.com/phlohouse/phlo/commit/44f8014cded475584b2c9948fe15935ac33f1aad))
* move dbt project under workflows ([#146](https://github.com/phlohouse/phlo/issues/146)) ([abe886d](https://github.com/phlohouse/phlo/commit/abe886db31525ce5cb8de9083ad759841081c077))
* nightscout airbyte ([02ccfd6](https://github.com/phlohouse/phlo/commit/02ccfd65b3911254c771731ef9ad92434ac7c82f))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([de3f44f](https://github.com/phlohouse/phlo/commit/de3f44fb16d82ea061e029844d11c7e29866af09))
* Observatory as core with plugin DX improvements ([#99](https://github.com/phlohouse/phlo/issues/99)) ([d881b73](https://github.com/phlohouse/phlo/commit/d881b7300c41df076fe4070db0f2c14a384ea484))
* observatory extensions ([#161](https://github.com/phlohouse/phlo/issues/161)) ([638d83f](https://github.com/phlohouse/phlo/commit/638d83f8bf0868ca5f05ac64fd6718497332d2b2))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/phlohouse/phlo/issues/79)) ([dc6d469](https://github.com/phlohouse/phlo/commit/dc6d469ee86e917e8ecc156f9be3fa82c2c9f4cf))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/phlohouse/phlo/issues/91)) ([8a9bb8f](https://github.com/phlohouse/phlo/commit/8a9bb8f6aa88eb852f3810b90b00fa9bb7ca0001))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/phlohouse/phlo/issues/94)) ([b38d02a](https://github.com/phlohouse/phlo/commit/b38d02a1e75e4d9bb724c6f4c9b976ef92448d96))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/phlohouse/phlo/issues/90)) ([ad81680](https://github.com/phlohouse/phlo/commit/ad81680cb82ad033ff4ba9381fab6ab678645e85))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/phlohouse/phlo/issues/88)) ([319280d](https://github.com/phlohouse/phlo/commit/319280d0e10e9cd0ccbf0a7b4255f9dad74f86f1))
* **observatory:** add server-side metadata caching ([#84](https://github.com/phlohouse/phlo/issues/84)) ([0caed77](https://github.com/phlohouse/phlo/commit/0caed77f4bd94459d6ec46be230d78f7bb75c335))
* **observatory:** add structured logging with Pino ([#93](https://github.com/phlohouse/phlo/issues/93)) ([b82534d](https://github.com/phlohouse/phlo/commit/b82534d55b646544d00679ed23a7e3ebe322019c))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/phlohouse/phlo/issues/86)) ([ad53974](https://github.com/phlohouse/phlo/commit/ad53974567e311a3580f4bd2b0011cc6be604b84))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/phlohouse/phlo/issues/83)) ([c12366f](https://github.com/phlohouse/phlo/commit/c12366f51c439ef33c4730752f41f6e060084a76))
* **observatory:** implement quality endpoints ([#74](https://github.com/phlohouse/phlo/issues/74)) ([0a19668](https://github.com/phlohouse/phlo/commit/0a1966868d531e33f7b9dfd79d0e1100e98cef1e))
* **observatory:** Initial Implementation ([#52](https://github.com/phlohouse/phlo/issues/52)) ([5f54eaf](https://github.com/phlohouse/phlo/commit/5f54eaf1702bb6116f98aca481da3adcb33afe21))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/phlohouse/phlo/issues/82)) ([3b8e2c5](https://github.com/phlohouse/phlo/commit/3b8e2c5d6397f13b6df47aa3ed78cf22e7f2e403))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/phlohouse/phlo/issues/77)) ([487d241](https://github.com/phlohouse/phlo/commit/487d241cbe69372bb7e67af01cfddabb462816d5))
* **observatory:** quality center drilldown ([#75](https://github.com/phlohouse/phlo/issues/75)) ([bfe1c16](https://github.com/phlohouse/phlo/commit/bfe1c163bcef7b9a74645414b4a9aeef9d465e30))
* **observatory:** settings and query guardrails ([#81](https://github.com/phlohouse/phlo/issues/81)) ([0fef4e5](https://github.com/phlohouse/phlo/commit/0fef4e530a91b7a1ec359e53952e5d2256ec611d))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/phlohouse/phlo/issues/85)) ([e109015](https://github.com/phlohouse/phlo/commit/e109015b74ce8176aef235bf7e5392d0465a5e2c))
* openmetadata dbt ([41cc345](https://github.com/phlohouse/phlo/commit/41cc3450e9ecc9be83e23892c564d2e90d700104))
* partition-scoped checks + failure sampling ([#63](https://github.com/phlohouse/phlo/issues/63)) ([78b7eaf](https://github.com/phlohouse/phlo/commit/78b7eaff8e55e4c1bb2df8c7f2b7f3ef8f548b20))
* PatternCheck and Github helpers ([7668dae](https://github.com/phlohouse/phlo/commit/7668dae67aae6d548f00ff8e866141a1ff46e1d2))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/phlohouse/phlo/issues/98)) ([86b2ec8](https://github.com/phlohouse/phlo/commit/86b2ec83cfdca9b986ef754ee8d5710f88235164))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([a519d4a](https://github.com/phlohouse/phlo/commit/a519d4ae1b919c4c7bd3362973ac0e4e271b25fc))
* publish to postgres ([fb8337b](https://github.com/phlohouse/phlo/commit/fb8337bed3fb437c65e911f5a3702339aa98e0ab))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/phlohouse/phlo/issues/89)) ([372fbe8](https://github.com/phlohouse/phlo/commit/372fbe877cf3582fe8db95e54c91220bd1aa8475))
* **quality:** check naming + metadata contract ([#57](https://github.com/phlohouse/phlo/issues/57)) ([c0a5f9a](https://github.com/phlohouse/phlo/commit/c0a5f9ab7007b4b66883ec68833f36c4cb96bbcd))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/phlohouse/phlo/issues/73)) ([39185fb](https://github.com/phlohouse/phlo/commit/39185fb64f50205ec3332caab2afc23fb96fc5d4))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([94a919d](https://github.com/phlohouse/phlo/commit/94a919da88c6e5be8b544789fe14ea9d1d319f47))
* refactor to dlt and partitions ([#12](https://github.com/phlohouse/phlo/issues/12)) ([d5872a6](https://github.com/phlohouse/phlo/commit/d5872a6a709031377d31ebd6ada55b239ce822e2))
* register phlo-api service plugin ([#121](https://github.com/phlohouse/phlo/issues/121)) ([a80cd05](https://github.com/phlohouse/phlo/commit/a80cd0557188fada1df9ec28abc24df373d919e8))
* **schemas:** add Trino-to-Pandas type mapping utilities ([a451ddb](https://github.com/phlohouse/phlo/commit/a451ddbdde1746e6b6a25a9f629c01e9b6953468))
* **security:** add enterprise security configuration options ([#117](https://github.com/phlohouse/phlo/issues/117)) ([113e7a3](https://github.com/phlohouse/phlo/commit/113e7a3091f5be87faa5818251b65ae39f15b2c4))
* standardise env config and add env export ([#130](https://github.com/phlohouse/phlo/issues/130)) ([1161154](https://github.com/phlohouse/phlo/commit/1161154f7a414aa6facd0bbfeeb5ffe3d2cdbb68))
* TanStack Table migration ([#80](https://github.com/phlohouse/phlo/issues/80)) ([6065af0](https://github.com/phlohouse/phlo/commit/6065af0aafee550b47dd47161b1959db9307bebe))
* **testing:** implement testing infrastructure per spec 001 ([a0caba9](https://github.com/phlohouse/phlo/commit/a0caba9a195439972f5ce921ccec900903531141))
* **test:** integration tests ([#126](https://github.com/phlohouse/phlo/issues/126)) ([8fde907](https://github.com/phlohouse/phlo/commit/8fde907f3f02655e93ac82bdc56f7cccf41cb148))
* trino password ([dbdad69](https://github.com/phlohouse/phlo/commit/dbdad692ba913530b2ff59924717e7544b1becac))
* updates ([7ac003f](https://github.com/phlohouse/phlo/commit/7ac003f5d36648c8f002352b13779327c23aaab1))
* updates ([8410e7f](https://github.com/phlohouse/phlo/commit/8410e7ffb775572e08a63f4c788b958603a04cc1))
* **validate:** warn when partition_date is declared but unused ([0b14e81](https://github.com/phlohouse/phlo/commit/0b14e815f803673c7c8e17affb78727686ef8890))
* warn vs blocking severity policy ([#62](https://github.com/phlohouse/phlo/issues/62)) ([f2080c7](https://github.com/phlohouse/phlo/commit/f2080c71ca90d7e4ee39173a1cc5656ad6ad10dc))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([29c8ae4](https://github.com/phlohouse/phlo/commit/29c8ae486c059699d8ad3002947a644e8e744bfb))
* add column reordering before schema casting in merge_to_table ([4b3f9ca](https://github.com/phlohouse/phlo/commit/4b3f9caf90375141173913ba97120de7dd43e6b2))
* add contents:read permission for checkout ([1083cac](https://github.com/phlohouse/phlo/commit/1083cac5847490896a39f948bd3a265cabe6fb7a))
* add per-file ignores and skip dbt-dependent tests in CI ([b7bb360](https://github.com/phlohouse/phlo/commit/b7bb3603f1a4e9b4cc0f1ea1054adf3b80acafe3))
* asset checks ([46b1f1f](https://github.com/phlohouse/phlo/commit/46b1f1f41d525895f1b6a529e21c811a1e9814f1))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/phlohouse/phlo/issues/16)) ([d690c23](https://github.com/phlohouse/phlo/commit/d690c23674b12a520abced719e93f10b9642c410))
* correct merge_config parameter in ingestion workflows ([e059452](https://github.com/phlohouse/phlo/commit/e059452bc2a9f233d2b4757bb6bdec3cd2c00b57))
* correct readme.md case to README.md in pyproject.toml ([bf6968d](https://github.com/phlohouse/phlo/commit/bf6968d4d751bf1e061ecdbbbddc6e36748972f1))
* dbt transforms for glucose-platform example ([ecbf499](https://github.com/phlohouse/phlo/commit/ecbf49939e366af3d344d1c9c6a7872c662e5b18))
* **dbt:** ensure translator description is always string ([#56](https://github.com/phlohouse/phlo/issues/56)) ([80e8000](https://github.com/phlohouse/phlo/commit/80e80005e3808335104b4ec736afbb2d6a6348a0))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/phlohouse/phlo/issues/38)) ([790895a](https://github.com/phlohouse/phlo/commit/790895afeec99eb9f416dd70ffa9f6c5896dc7a3))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/phlohouse/phlo/issues/50)) ([759f8ff](https://github.com/phlohouse/phlo/commit/759f8ff956c63fd6642b6514b9f1665cdd2556ce))
* **deps:** update observatory-js ([#115](https://github.com/phlohouse/phlo/issues/115)) ([f0d7bd1](https://github.com/phlohouse/phlo/commit/f0d7bd156382db63b60fa2ffcf5e979ca90e081e))
* **deps:** update observatory-js ([#154](https://github.com/phlohouse/phlo/issues/154)) ([d9bb1cf](https://github.com/phlohouse/phlo/commit/d9bb1cff10827253e2af1e7f2276cd27be6287bd))
* docker exec working directory and volume mount configuration ([09b9f5c](https://github.com/phlohouse/phlo/commit/09b9f5c995650ef7de279c51664c342780ec41ed))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/phlohouse/phlo/issues/2)) ([e4c5c92](https://github.com/phlohouse/phlo/commit/e4c5c926030581c5f4aa5276bc4c28309ea25fab))
* fix exports and remove print() ([#67](https://github.com/phlohouse/phlo/issues/67)) ([9a6f6f5](https://github.com/phlohouse/phlo/commit/9a6f6f5d3568688362132cc8de412ff5b9eb3838))
* fixes ([a7ac3e2](https://github.com/phlohouse/phlo/commit/a7ac3e216927d97d07caf3c21203d925fbf58733))
* glucose demo ([ae5a9b9](https://github.com/phlohouse/phlo/commit/ae5a9b9ee3e5fe36384047db020d99521877e36e))
* handle ValueError in arrow table casting ([812262c](https://github.com/phlohouse/phlo/commit/812262c00669440c1f39f848d1c28dc990bcf4ef))
* harden runtime service and CLI reliability ([#184](https://github.com/phlohouse/phlo/issues/184)) ([9677ef6](https://github.com/phlohouse/phlo/commit/9677ef651f9e7383d69df0e44b414fed3f08f95c))
* **iceberg:** stabilize integration endpoint resolution ([#189](https://github.com/phlohouse/phlo/issues/189)) ([c74d826](https://github.com/phlohouse/phlo/commit/c74d8264f4706b842088bc92f17120c147e14ae3))
* ignore test_quality.py in CI (imports non-existent module) ([9a832b2](https://github.com/phlohouse/phlo/commit/9a832b23f1a53fc97230fc7e48049abf4935c1af))
* import DbtCliResource at module level for type resolution ([ec27f73](https://github.com/phlohouse/phlo/commit/ec27f733be03fe6c3b7129955de871244a1e18fc))
* improve Nessie sensors and apply ruff formatting ([1b69ce2](https://github.com/phlohouse/phlo/commit/1b69ce2ddb2795977e64495d7336d175b25e5fa0))
* linting and type checking issues ([#9](https://github.com/phlohouse/phlo/issues/9)) ([0fc5d3f](https://github.com/phlohouse/phlo/commit/0fc5d3ffa283fc07d680c6988e231d0c0a6eb54e))
* make sure dbt compile is run ([7c81740](https://github.com/phlohouse/phlo/commit/7c81740cf7be172f72c1a5d00a171e4ecdeedba8))
* mark more tests as integration and format code ([836e107](https://github.com/phlohouse/phlo/commit/836e10733ee3924fc2e047e9ca8b90bdc1f7038f))
* **metrics:** replace placeholder runtime collector logic ([#190](https://github.com/phlohouse/phlo/issues/190)) ([32b5278](https://github.com/phlohouse/phlo/commit/32b5278dbff4910f510cd00206e8f3aa59969d03))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/phlohouse/phlo/issues/92)) ([69e6582](https://github.com/phlohouse/phlo/commit/69e65821f081063857bcad6475a0f1e0fc879325))
* **observatory:** cache plugin registry responses ([00f862b](https://github.com/phlohouse/phlo/commit/00f862b6d201b8fe83c5e3754d14028c0257d62d))
* **observatory:** harden service discovery and plugins fallback ([52858a1](https://github.com/phlohouse/phlo/commit/52858a14f3ae7ede4d03f35568307363a5eeab2e))
* openlineage ([9defd1d](https://github.com/phlohouse/phlo/commit/9defd1d8cda769234fc1ee00bff1e9865e4928fc))
* openmetadata trino ([ad8b506](https://github.com/phlohouse/phlo/commit/ad8b5065d692d318749d0fbe3f85c69d966d55b5))
* ports and datasource ([6bb90ac](https://github.com/phlohouse/phlo/commit/6bb90ac523535d574656fbc924c4ca9eede0e390))
* postgres publish for marts and schema alignment ([4c21a79](https://github.com/phlohouse/phlo/commit/4c21a7914443a28a3e4285f5a2704ca583777907))
* quality/test behavior and observatory settings typing ([#179](https://github.com/phlohouse/phlo/issues/179)) ([4fbe108](https://github.com/phlohouse/phlo/commit/4fbe1087fb908dbbebd87c0980a3eab291afbf66))
* remove GitHub models from glucose-platform example ([06a2c17](https://github.com/phlohouse/phlo/commit/06a2c17b1e7262d83c853a1058f9a8a75e3ff629))
* remove type hint from dbt_assets to avoid annotation resolution ([b0f75eb](https://github.com/phlohouse/phlo/commit/b0f75ebc6ba59f4ed2598008670e92ffbed3537d))
* repair 12 failing unit tests ([198fa1d](https://github.com/phlohouse/phlo/commit/198fa1dbcdbab898a5e269d701eac4704ec9c4ff))
* resolve Generator type annotation error in dbt discovery ([24b54a3](https://github.com/phlohouse/phlo/commit/24b54a3e399e1457cff37ff6f5faa82663458431))
* resolve lint errors for CI ([ed4dc9e](https://github.com/phlohouse/phlo/commit/ed4dc9e5b80f0e2e288af4097791b04148b99287))
* resolve type-check and sql-lint errors ([088d6f0](https://github.com/phlohouse/phlo/commit/088d6f00b5edaaa8c957dff123ace17ebacbf7d8))
* stabilize release + runnable lakehouse/docs flow ([#171](https://github.com/phlohouse/phlo/issues/171)) ([a63b8bd](https://github.com/phlohouse/phlo/commit/a63b8bdac4629714397253679a3a0ce1523a345a))
* superset ([c322959](https://github.com/phlohouse/phlo/commit/c32295918ca05f6d40ff8951ee59b07bdb05d86a))
* superset setup ([adb9877](https://github.com/phlohouse/phlo/commit/adb98773666a7c960988a099e939638f957a5bca))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/phlohouse/phlo/issues/131)) ([7095974](https://github.com/phlohouse/phlo/commit/7095974f540edd029f838cd0fb2aafd40a86072a))
* update pyiceberg expression import from IsIn to In ([6dfbc2e](https://github.com/phlohouse/phlo/commit/6dfbc2e12dda798f369e0f2a2ea4ea7f1132f60b))
* use versioning prerelease for alpha releases ([7a007dc](https://github.com/phlohouse/phlo/commit/7a007dc1ff4c195e8b8b3945e8be46204e97b57d))


### Documentation

* add badges, update install to use uv/PyPI ([48bfd3c](https://github.com/phlohouse/phlo/commit/48bfd3c781764bed7917f651877a2ba57d29d83f))
* add comprehensive audit compliance review ([#27](https://github.com/phlohouse/phlo/issues/27)) ([0288819](https://github.com/phlohouse/phlo/commit/0288819f5d4503f66b635639eaa5d145b6d31616))
* add comprehensive documentation for all components ([442ff81](https://github.com/phlohouse/phlo/commit/442ff81d3322925829ea177dea0d5d98d15cb61c))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/phlohouse/phlo/issues/29)) ([79bffc0](https://github.com/phlohouse/phlo/commit/79bffc0b6db394ba6bcc663dc189012bf6feff5e))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/phlohouse/phlo/issues/28)) ([78847e5](https://github.com/phlohouse/phlo/commit/78847e5b82b1994aef4bb0530c051604cd21fcd3))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/phlohouse/phlo/issues/10)) ([1bfcd4c](https://github.com/phlohouse/phlo/commit/1bfcd4cca03318a5804244f8f72596f25a99baea))
* **adr:** add retrospective decisions ([#76](https://github.com/phlohouse/phlo/issues/76)) ([7443662](https://github.com/phlohouse/phlo/commit/744366221251080b5cc86add90c4069ce27c7f7a))
* **blog:** humanise writing style across blog series ([#178](https://github.com/phlohouse/phlo/issues/178)) ([59498c0](https://github.com/phlohouse/phlo/commit/59498c0a4548882bf526d1994ba0be3d8cf112e6))
* **blog:** updates ([#163](https://github.com/phlohouse/phlo/issues/163)) ([4b4f54f](https://github.com/phlohouse/phlo/commit/4b4f54f1f6688ed7c6f93defa5418f31cfc3f7c0))
* clean quickstart and blog structure updates ([#187](https://github.com/phlohouse/phlo/issues/187)) ([9b1814f](https://github.com/phlohouse/phlo/commit/9b1814f259c0099a4ad7ceda45764dc173137059))
* clean up and reorganize documentation ([ace7660](https://github.com/phlohouse/phlo/commit/ace76603c3c2a164577814a6cf17eec347e7cd2f))
* comprehensive usability audit with recommendations ([#22](https://github.com/phlohouse/phlo/issues/22)) ([c9c7d10](https://github.com/phlohouse/phlo/commit/c9c7d105091a30e92d6bd46b20b494e1bc2a1146))
* create comprehensive quality checks catalog ([#155](https://github.com/phlohouse/phlo/issues/155)) ([0782207](https://github.com/phlohouse/phlo/commit/078220744a0c9ab7087b545aa0a49297227743ab))
* document dbt-to-Pandera schema generation feature ([#156](https://github.com/phlohouse/phlo/issues/156)) ([33fcdda](https://github.com/phlohouse/phlo/commit/33fcdda4f9edd4bcd295e112c3b8231eda0eecb7))
* **examples:** add complete test examples using phlo.testing fixtures ([6b68652](https://github.com/phlohouse/phlo/commit/6b68652247838d282b00e81d5416f63fda5a085b))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/phlohouse/phlo/issues/15)) ([2a9a179](https://github.com/phlohouse/phlo/commit/2a9a17909ce02fa17579494e07cac53ae3ae1d3f))
* fold in work-style, git safety, build/test, and tools guidance ([99110ac](https://github.com/phlohouse/phlo/commit/99110acb280a879460182995a373859cc9dda40f))
* refactor README to follow best practices ([#25](https://github.com/phlohouse/phlo/issues/25)) ([4a7b4d5](https://github.com/phlohouse/phlo/commit/4a7b4d58ac89ed69e9a918d951b242c86f059fa9))
* refresh AGENTS guidance ([#144](https://github.com/phlohouse/phlo/issues/144)) ([05b8684](https://github.com/phlohouse/phlo/commit/05b8684b4f56c2516af73a4311f08d1194ff85c1))
* remove license badge ([9e02626](https://github.com/phlohouse/phlo/commit/9e0262616c5b3166fedc843055706041e80cdd83))
* reorganize documentation into logical directory structure ([#26](https://github.com/phlohouse/phlo/issues/26)) ([b921510](https://github.com/phlohouse/phlo/commit/b921510919d6c4d054a4f8bdc616275246c92575))
* simplify README and move planning docs to specs/ ([9b46f4a](https://github.com/phlohouse/phlo/commit/9b46f4a41862902d86e125853cb7aa90174cbaa2))
* update all documentation ([#129](https://github.com/phlohouse/phlo/issues/129)) ([b47f54e](https://github.com/phlohouse/phlo/commit/b47f54ed40c46045bcb0895a4f1f182c089d6862))
* update blog posts with correct Nessie branching and WAP pattern ([c1b4e2c](https://github.com/phlohouse/phlo/commit/c1b4e2c24953a9cb1d9a836aebbe44a948547a09))
* update blog posts with current examples ([#33](https://github.com/phlohouse/phlo/issues/33)) ([bca1f9d](https://github.com/phlohouse/phlo/commit/bca1f9d3f0cd48da3a65cce96fc79a0ba47a7a38))
* update documentation for pip installation and plugin system ([#108](https://github.com/phlohouse/phlo/issues/108)) ([ad47b1b](https://github.com/phlohouse/phlo/commit/ad47b1bee1d2b667550482def013126f7a051b57))


### Code Refactoring

* ([#13](https://github.com/phlohouse/phlo/issues/13)) ([163af69](https://github.com/phlohouse/phlo/commit/163af694f4d4e3727e54440fe37111e8a28db363))

## [0.3.0](https://github.com/iamgp/phlo/compare/v0.2.0...v0.3.0) (2026-01-02)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
* add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
* add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
* add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
* add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
* add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
* add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
* add hook bus and update plugins to use them ([#111](https://github.com/iamgp/phlo/issues/111)) ([fa06867](https://github.com/iamgp/phlo/commit/fa06867ac91a2a59dbacb03bcfb531df5c38bae1))
* add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
* add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
* add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
* add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
* add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
* add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
* add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
* add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
* add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
* added a dedicated image for the hub UI  ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
* advanced reconciliation checks ([#128](https://github.com/iamgp/phlo/issues/128)) ([6c044cb](https://github.com/iamgp/phlo/commit/6c044cb0cc68406c5ffba0aac43c2b97f5973eb9))
* airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
* **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
* auto-configure services for plug-and-play installation ([#119](https://github.com/iamgp/phlo/issues/119)) ([28d81c4](https://github.com/iamgp/phlo/commit/28d81c42939570e2ab82063558eff4b9cc492ebd))
* auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
* blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
* **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
* datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
* docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
* docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
* great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
* hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/iamgp/phlo/issues/118)) ([99ca691](https://github.com/iamgp/phlo/commit/99ca6910df66ba6d4d0307f0ebf08c52b391f4c1))
* **iceberg:** add maintenance observability ([#127](https://github.com/iamgp/phlo/issues/127)) ([cc04def](https://github.com/iamgp/phlo/commit/cc04defd9727ba805bf5373cb0a3d07a52ad262a))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
* initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
* introduce golden-path e2e workflow test ([#132](https://github.com/iamgp/phlo/issues/132)) ([481d3ab](https://github.com/iamgp/phlo/commit/481d3ab344724195ea8fbc3ea9c51240f8ac7494))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
* make check ([#133](https://github.com/iamgp/phlo/issues/133)) ([561e4a6](https://github.com/iamgp/phlo/commit/561e4a6a16f03c412131324990960fcf388b5f29))
* marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/iamgp/phlo/issues/120)) ([0ad792b](https://github.com/iamgp/phlo/commit/0ad792b6151863975b660d6a05e729bd947e480b))
* migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
* nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
* publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
* refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
* register phlo-api service plugin ([#121](https://github.com/iamgp/phlo/issues/121)) ([6c8695a](https://github.com/iamgp/phlo/commit/6c8695af873b3140c1d91250183f545e0e2e3171))
* **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
* **security:** add enterprise security configuration options ([#117](https://github.com/iamgp/phlo/issues/117)) ([3e0d4aa](https://github.com/iamgp/phlo/commit/3e0d4aafd0ee181cfdc81553daf7010dafe94054))
* standardise env config and add env export ([#130](https://github.com/iamgp/phlo/issues/130)) ([fba3e0d](https://github.com/iamgp/phlo/commit/fba3e0d08bfd8ca850b89dbae70de06563176150))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
* **test:** integration tests ([#126](https://github.com/iamgp/phlo/issues/126)) ([6e096ee](https://github.com/iamgp/phlo/commit/6e096eef96c88e1cbd6d6d0ec92be4d7cc53f643))
* trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
* updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
* updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
* **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
* add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
* asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
* correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
* correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
* dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
* glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
* handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
* ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
* import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
* improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
* linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
* make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
* mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))
* openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
* openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
* ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
* postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
* remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
* remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
* repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
* resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
* resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
* resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
* superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
* superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/iamgp/phlo/issues/131)) ([5e68e28](https://github.com/iamgp/phlo/commit/5e68e282d44ee5157c44ddf8b1737598c5c2c7d4))
* update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
* use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))


### Documentation

* add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
* add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
* add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))
* clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
* comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
* **examples:** add complete test examples using phlo.testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
* refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
* remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
* reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
* simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
* update all documentation ([#129](https://github.com/iamgp/phlo/issues/129)) ([19be8f0](https://github.com/iamgp/phlo/commit/19be8f0eb033743dae7586f50f9a263f700b246c))
* update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
* update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))
* update documentation for pip installation and plugin system ([#108](https://github.com/iamgp/phlo/issues/108)) ([6728346](https://github.com/iamgp/phlo/commit/6728346fd74da8b32ac2d071ed4fc53030bfabfd))


### Code Refactoring

* ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))

## [0.1.0-alpha.2](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.2...v0.1.0-alpha.2) (2025-12-26)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
* add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
* add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
* add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
* add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
* add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
* add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
* add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
* add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
* add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
* add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
* add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
* add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
* add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
* add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
* add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
* added a dedicated image for the hub UI  ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
* airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
* **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
* auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
* blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
* **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
* datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
* docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
* docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
* great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
* hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
* initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
* marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
* migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
* nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
* publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
* refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
* **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
* trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
* updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
* updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
* **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
* add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
* asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
* correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
* correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
* dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
* glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
* handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
* ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
* import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
* improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
* linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
* make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
* mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))
* openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
* openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
* ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
* postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
* remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
* remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
* repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
* resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
* resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
* resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
* superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
* superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
* update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
* use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))


### Documentation

* add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
* add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
* add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))
* clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
* comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
* **examples:** add complete test examples using phlo.testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
* refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
* remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
* reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
* simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
* update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
* update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))


### Code Refactoring

* ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))

## [0.1.0-alpha.1](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.1...v0.1.0-alpha.1) (2025-12-26)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError

### Features

* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))


### Documentation

* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))

## [0.1.0-alpha.1](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.0...v0.1.0-alpha.1) (2025-12-07)

### ⚠ BREAKING CHANGES

- Remove phlo contracts module in favor of dbt native governance
  - Delete src/phlo/contracts/ directory
  - Delete phlo contract CLI command
  - Delete contracts tests
  - Rely on dbt contracts, freshness, and tests for governance
- Complete removal of DuckLake architecture

### Features

- add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
- add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
- add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
- add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
- add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
- add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
- add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
- add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
- add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
- add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
- add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
- add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
- add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
- add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
- add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
- add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
- add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
- add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
- added a dedicated image for the hub UI ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
- airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
- **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
- auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
- blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
- **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
- centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
- **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
- **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
- datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
- datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
- docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
- docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
- DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
- great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
- hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
- implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
- implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
- **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
- initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
- logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
- marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
- migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
- nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
- **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
- openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
- PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
- **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
- publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
- **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
- refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
- **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
- **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
- trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
- updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
- updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
- **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))

### Bug Fixes

- add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
- add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
- add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
- asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
- correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
- correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
- correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
- dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
- **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
- docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
- Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
- fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
- glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
- handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
- ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
- import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
- improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
- linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
- make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
- mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
- openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
- openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
- ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
- postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
- remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
- remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
- repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
- resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
- resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
- resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
- superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
- superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
- update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
- use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))

### Documentation

- add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
- add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
- add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
- add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
- add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
- address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
- clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
- comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
- **examples:** add complete test examples using phlo_testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
- fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
- refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
- remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
- reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
- simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
- update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
- update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))

### Code Refactoring

- ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))
