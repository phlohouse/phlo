### Fixed
- phlo, phlo-api: apply `authentication:` and `api.authorization.mode` in phlo.yaml to the API in the stack; empty variables no longer win over them
- phlo: `phlo services init` writes the sign-in choice once, under `authentication:`, so changing it there is enough
- phlo-api: pass `PHLO_ENVIRONMENT` and `PHLO_REGULATED` from the shell to the API, so its checks of who may do what match the environment
- phlo: `phlo services preflight` counts for production a sign-in service or no sign-in chosen in phlo.yaml
- phlo: changing `services.nessie` or `services.dagster` before the first `phlo services init` no longer leaves out Observatory and phlo-api; only a command or workspace of your own asks for `environments:`
- phlo: leave a container of your own out of the stack with `enabled: false`
- phlo: `services.<name>.logging` with only `max_size` or only `max_files` takes the other from `infrastructure.logging`
- phlo-kafka: a broker whose `KAFKA_PORT` is changed tells programs outside the stack that port
- phlo-oauth2-proxy: the default sign-in callback follows `TRAEFIK_DOMAIN` and `PHLO_API_HOST`
- phlo-catalog-plugin, phlo-api: outside the stack, the catalogue is reached at `PHLO_CATALOG_PORT`
- phlo-dagster, phlo-airflow, phlo-api: read the workflows from the folder that `PHLO_WORKFLOWS_PATH` names, as the CLI does
- phlo-dagster, phlo-airflow, phlo-api, phlo-trino, phlo-nessie: `ICEBERG_WAREHOUSE_PATH`, `ICEBERG_S3_REGION`, `S3_PATH_STYLE_ACCESS` and `TRINO_CATALOG` under `env:` reach every container that uses them
- phlo: the settings page says which sign-in settings must agree with phlo.yaml, and lists each variable once

### Removed
- phlo: `ENVIRONMENT` no longer stands in for `PHLO_ENVIRONMENT`; it changed the logs but not the security checks
- phlo: `container_name`, `service_name`, `host` and `internal_host` under `infrastructure.services`, which stopped `phlo services init`; the block takes the keys that `services` takes
- phlo: `infrastructure.container_naming_pattern`, `network.name` and `network.driver`, which did not change any container or network
- phlo: `PHLO_DEPLOYMENT_ID`, which nothing read
- phlo-nessie, phlo-trino, phlo-grafana, phlo-prometheus: `NESSIE_VERSION`, `TRINO_VERSION`, `GRAFANA_VERSION` and `PROMETHEUS_VERSION`, which did not choose the version that runs
- phlo-trino: `TRINO_QUERY_CACHE_ENABLED`, `TRINO_QUERY_CACHE_MAX_SIZE` and `TRINO_QUERY_CACHE_TTL`, which did not turn on a cache
- phlo-postgres: `POSTGRES_SSL_CERT_FILE`, `POSTGRES_SSL_KEY_FILE` and `POSTGRES_SSL_CA_FILE`, which did not reach PostgreSQL; `tls:` in phlo.yaml turns on TLS
- phlo-kafka: `KAFKA_SCHEMA_POLICY` and `KAFKA_DEAD_LETTER_RETENTION_MS`, which nothing read
- phlo-iceberg, phlo-delta: `ICEBERG_STAGING_PATH`, `DELTA_STAGING_PATH` and `DELTA_DEFAULT_NAMESPACE`, which nothing read
- phlo-openmetadata, phlo-sling, phlo-polaris: `OPENMETADATA_SYNC_INTERVAL_SECONDS`, `SLING_CONNECTIONS_DIR` and `POLARIS_QUERY_ENGINE`, which nothing read
