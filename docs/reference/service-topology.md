# Services and ports

<!-- Generated from package service manifests by scripts/generate_reference_docs.py. Do not edit directly. -->

Every service that a phlo package can add to your stack, and the port to open on your computer. Your project runs only the ones it uses: `uv run phlo services status` lists them.

To use another port, set the variable in brackets, for example `DAGSTER_PORT: 10106` under [`env` in `phlo.yaml`](configuration.md#env), and run `uv run phlo services init` again.

- **Starts after** lists what must run first. A name in *italics* is a job and not a service: whichever service in your stack does it.
- **Does the job** is what other services can use it for.
- **Added by** is `default` if `phlo services init` adds the service once its package is installed. Otherwise it is the profile, or `name`, to give to `phlo services add`.

[How services are connected](../architecture/service-topology.md) explains the design.

| Service | Port on your computer | Starts after | Does the job | Added by | Package |
| --- | --- | --- | --- | --- | --- |
| `airflow` | 10016 (`AIRFLOW_PORT`) | `postgres` |  | default | [phlo-airflow](../../packages/phlo-airflow/src/phlo_airflow/service.yaml) |
| `airflow-dag-processor` | None | `airflow` |  | default | [phlo-airflow](../../packages/phlo-airflow/src/phlo_airflow/airflow-dag-processor.yaml) |
| `airflow-scheduler` | None | `airflow`, `nessie`, `trino` |  | default | [phlo-airflow](../../packages/phlo-airflow/src/phlo_airflow/airflow-scheduler.yaml) |
| `alerts-docker` | None | Nothing |  | `name` | [phlo-alerting](../../packages/phlo-alerting/src/phlo_alerting/alerts-docker.yaml) |
| `alloy` | 12345 (`ALLOY_PORT`) | `alloy-docker`, `loki` |  | `observability` | [phlo-alloy](../../packages/phlo-alloy/src/phlo_alloy/service.yaml) |
| `alloy-docker` | None | Nothing |  | `observability` | [phlo-alloy](../../packages/phlo-alloy/src/phlo_alloy/alloy-docker-daemon.yaml) |
| `catalog` | 8085 (`PHLO_CATALOG_PORT`) | `postgres` | *data_catalog* | `name` | [phlo-catalog-plugin](../../packages/phlo-catalog-plugin/src/phlo_catalog_plugin/service.yaml) |
| `clickhouse` | 8123 (`CLICKHOUSE_HTTP_PORT`)<br>19000 (`CLICKHOUSE_NATIVE_PORT`)<br>9363 (`CLICKHOUSE_METRICS_PORT`) | Nothing |  | `name` | [phlo-clickhouse](../../packages/phlo-clickhouse/src/phlo_clickhouse/service.yaml) |
| `clickhouse-setup` | None | `clickhouse` |  | `name` | [phlo-clickhouse](../../packages/phlo-clickhouse/src/phlo_clickhouse/clickhouse-setup.yaml) |
| `clickstack` | 18080 (`CLICKSTACK_PORT`)<br>18123 (`CLICKSTACK_HTTP_PORT`)<br>19002 (`CLICKSTACK_NATIVE_PORT`)<br>14317 (`CLICKSTACK_OTLP_GRPC_PORT`)<br>14318 (`CLICKSTACK_OTLP_HTTP_PORT`) | Nothing |  | `observability` | [phlo-clickstack](../../packages/phlo-clickstack/src/phlo_clickstack/service.yaml) |
| `dagster` | 10006 (`DAGSTER_PORT`) | `dagster-code`, `postgres` |  | default | [phlo-dagster](../../packages/phlo-dagster/src/phlo_dagster/service.yaml) |
| `dagster-code` | None | `postgres` |  | default | [phlo-dagster](../../packages/phlo-dagster/src/phlo_dagster/dagster-code.yaml) |
| `dagster-daemon` | None | `dagster`, `nessie`, `trino` |  | default | [phlo-dagster](../../packages/phlo-dagster/src/phlo_dagster/dagster-daemon.yaml) |
| `dbos-worker` | None | `nessie`, `postgres`, `trino` |  | `name` | [phlo-dbos](../../packages/phlo-dbos/src/phlo_dbos/service.yaml) |
| `dex` | 5556 (`DEX_PORT`) | Nothing |  | `name` | [phlo-oauth2-proxy](../../packages/phlo-oauth2-proxy/src/phlo_oauth2_proxy/dex.yaml) |
| `gateway` | None | `oauth2-proxy` |  | `name` | [phlo-oauth2-proxy](../../packages/phlo-oauth2-proxy/src/phlo_oauth2_proxy/gateway.yaml) |
| `grafana` | 3003 (`GRAFANA_PORT`) | `alloy`, `loki`, `postgres`, `postgres-exporter`, `prometheus` |  | `observability` | [phlo-grafana](../../packages/phlo-grafana/src/phlo_grafana/service.yaml) |
| `hasura` | 8082 (`HASURA_PORT`) | `postgres` |  | `api` | [phlo-hasura](../../packages/phlo-hasura/src/phlo_hasura/service.yaml) |
| `kafka` | 10021 (`KAFKA_PORT`) | Nothing |  | `name` | [phlo-kafka](../../packages/phlo-kafka/src/phlo_kafka/service.yaml) |
| `loki` | 3100 (`LOKI_PORT`) | `loki-setup` |  | `observability` | [phlo-loki](../../packages/phlo-loki/src/phlo_loki/service.yaml) |
| `loki-setup` | None | Nothing |  | `observability` | [phlo-loki](../../packages/phlo-loki/src/phlo_loki/loki-setup.yaml) |
| `minio` | 10001 (`MINIO_API_PORT`)<br>10002 (`MINIO_CONSOLE_PORT`) | `minio-volume-setup` | *object_store* | default | [phlo-minio](../../packages/phlo-minio/src/phlo_minio/service.yaml) |
| `minio-setup` | None | `minio` |  | default | [phlo-minio](../../packages/phlo-minio/src/phlo_minio/minio-setup.yaml) |
| `minio-volume-setup` | None | Nothing |  | `name` | [phlo-minio](../../packages/phlo-minio/src/phlo_minio/minio-volume-setup.yaml) |
| `nessie` | 10003 (`NESSIE_PORT`) | `postgres`, *object_store* |  | default | [phlo-nessie](../../packages/phlo-nessie/src/phlo_nessie/service.yaml) |
| `nessie-reader` | 10013 (`NESSIE_READER_PORT`) | `nessie`, *object_store* |  | `name` | [phlo-nessie](../../packages/phlo-nessie/src/phlo_nessie/reader-service.yaml) |
| `oauth2-proxy` | None | Nothing |  | `name` | [phlo-oauth2-proxy](../../packages/phlo-oauth2-proxy/src/phlo_oauth2_proxy/service.yaml) |
| `observatory` | 3001 (`OBSERVATORY_PORT`) | `phlo-api` |  | `api` | [phlo-observatory](../../packages/phlo-observatory/src/phlo_observatory/service.yaml) |
| `openmetadata` | 8585 (`OPENMETADATA_PORT`) | `openmetadata-elasticsearch`, `openmetadata-mysql`, `openmetadata-setup` |  | `openmetadata` | [phlo-openmetadata](../../packages/phlo-openmetadata/src/phlo_openmetadata/service.yaml) |
| `openmetadata-admin-setup` | None | `openmetadata` |  | `openmetadata` | [phlo-openmetadata](../../packages/phlo-openmetadata/src/phlo_openmetadata/openmetadata-admin-setup.yaml) |
| `openmetadata-elasticsearch` | None | Nothing |  | `openmetadata` | [phlo-openmetadata](../../packages/phlo-openmetadata/src/phlo_openmetadata/openmetadata-elasticsearch-setup.yaml) |
| `openmetadata-mysql` | None | Nothing |  | `openmetadata` | [phlo-openmetadata](../../packages/phlo-openmetadata/src/phlo_openmetadata/openmetadata-mysql-setup.yaml) |
| `openmetadata-setup` | None | `openmetadata-elasticsearch`, `openmetadata-mysql` |  | `openmetadata` | [phlo-openmetadata](../../packages/phlo-openmetadata/src/phlo_openmetadata/openmetadata-setup.yaml) |
| `pgweb` | 8081 (`PGWEB_PORT`) | `postgres` |  | default | [phlo-pgweb](../../packages/phlo-pgweb/src/phlo_pgweb/service.yaml) |
| `phlo-api` | 4000 (`PHLO_API_PORT`) | `postgres` | *sql_endpoint* | `api` | [phlo-api](../../packages/phlo-api/src/phlo_api/service.yaml) |
| `phlo-notebook-kernels` | 10090 (`PHLO_NOTEBOOK_GATEWAY_PORT`) | `phlo-notebook-kernels-token-setup` |  | `notebooks` | [phlo-api](../../packages/phlo-api/src/phlo_api/notebook-kernels.yaml) |
| `phlo-notebook-kernels-token-setup` | None | Nothing |  | `notebooks` | [phlo-api](../../packages/phlo-api/src/phlo_api/notebook-kernels-token-setup.yaml) |
| `phlo-observer` | 10010 (`PHLO_OBSERVER_PORT`) | `phlo-observer-db-setup`, `postgres` |  | `observability` | [phlo-observe-plugin](../../packages/phlo-observe-plugin/src/phlo_observe_plugin/service.yaml) |
| `phlo-observer-db-setup` | None | `postgres` |  | `observability` | [phlo-observe-plugin](../../packages/phlo-observe-plugin/src/phlo_observe_plugin/db-setup.yaml) |
| `polaris` | 10018 (`POLARIS_PORT`) | `polaris-bootstrap`, *object_store* |  | `name` | [phlo-polaris](../../packages/phlo-polaris/src/phlo_polaris/service.yaml) |
| `polaris-bootstrap` | None | `postgres` |  | `name` | [phlo-polaris](../../packages/phlo-polaris/src/phlo_polaris/polaris-bootstrap-daemon.yaml) |
| `postgres` | 10000 (`POSTGRES_PORT`) | `postgres-volume-setup` |  | default | [phlo-postgres](../../packages/phlo-postgres/src/phlo_postgres/service.yaml) |
| `postgres-exporter` | 9187 (`POSTGRES_EXPORTER_PORT`) | `postgres` |  | `observability` | [phlo-postgres](../../packages/phlo-postgres/src/phlo_postgres/exporter_service.yaml) |
| `postgres-volume-setup` | None | Nothing |  | `name` | [phlo-postgres](../../packages/phlo-postgres/src/phlo_postgres/volume_setup.yaml) |
| `postgrest` | 3002 (`POSTGREST_PORT`) | `postgres` |  | `api` | [phlo-postgrest](../../packages/phlo-postgrest/src/phlo_postgrest/service.yaml) |
| `prometheus` | 9090 (`PROMETHEUS_PORT`) | `prometheus-docker`, `prometheus-setup` |  | `observability` | [phlo-prometheus](../../packages/phlo-prometheus/src/phlo_prometheus/service.yaml) |
| `prometheus-docker` | None | Nothing |  | `observability` | [phlo-prometheus](../../packages/phlo-prometheus/src/phlo_prometheus/prometheus-docker-daemon.yaml) |
| `prometheus-setup` | None | Nothing |  | `observability` | [phlo-prometheus](../../packages/phlo-prometheus/src/phlo_prometheus/prometheus-setup.yaml) |
| `rustfs` | 9000 (`RUSTFS_API_PORT`)<br>9001 (`RUSTFS_CONSOLE_PORT`) | `rustfs-volume-setup` | *object_store* | `name` | [phlo-rustfs](../../packages/phlo-rustfs/src/phlo_rustfs/service.yaml) |
| `rustfs-setup` | None | `rustfs` |  | `name` | [phlo-rustfs](../../packages/phlo-rustfs/src/phlo_rustfs/rustfs-setup.yaml) |
| `rustfs-volume-setup` | None | Nothing |  | `name` | [phlo-rustfs](../../packages/phlo-rustfs/src/phlo_rustfs/rustfs-volume-setup.yaml) |
| `seaweedfs` | 8333 (`SEAWEEDFS_S3_PORT`) | Nothing | *object_store* | `name` | [phlo-seaweedfs](../../packages/phlo-seaweedfs/src/phlo_seaweedfs/service.yaml) |
| `superset` | 10007 (`SUPERSET_PORT`) | `postgres`, *sql_endpoint* |  | default | [phlo-superset](../../packages/phlo-superset/src/phlo_superset/service.yaml) |
| `traefik` | 80 (`TRAEFIK_HTTP_PORT`) | `traefik-docker` | *ingress* | `proxy` | [phlo-traefik](../../packages/phlo-traefik/src/phlo_traefik/service.yaml) |
| `traefik-docker` | None | Nothing |  | `proxy` | [phlo-traefik](../../packages/phlo-traefik/src/phlo_traefik/traefik-docker-daemon.yaml) |
| `trino` | 10005 (`TRINO_PORT`) | `nessie`, *object_store* | *sql_endpoint* | default | [phlo-trino](../../packages/phlo-trino/src/phlo_trino/service.yaml) |
| `trino-audit` | None | Nothing |  | `name` | [phlo-trino](../../packages/phlo-trino/src/phlo_trino/audit-service.yaml) |
| `trino-preview` | None | `trino`, *object_store* |  | `api` | [phlo-trino](../../packages/phlo-trino/src/phlo_trino/preview-service.yaml) |
