# phlo-traefik

Traefik, a reverse proxy, for phlo.

## Overview

Provides local reverse proxy for accessing phlo services by hostname:
- `http://dagster.phlo.localhost`
- `http://minio.phlo.localhost`
- `http://trino.phlo.localhost`

## Usage

```bash
phlo services start --service traefik
open http://dagster.phlo.localhost
```

## Configuration

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `TRAEFIK_HTTP_PORT` | `80` | Host port for Traefik HTTP entrypoint |
| `TRAEFIK_DOMAIN` | `phlo.localhost` | Base domain for service hostnames |
| `TRAEFIK_TRUSTED_IPS` | empty | Comma-separated IPs or CIDRs whose `X-Forwarded-*` headers Traefik keeps |

## Routed Services

The following services are automatically routed when Traefik is enabled:

| Hostname | Service | Port |
|----------|---------|------|
| `observatory.phlo.localhost` | Observatory | 3000 |
| `api.phlo.localhost` | phlo API | 4000 |
| `dagster.phlo.localhost` | Dagster | 3000 |
| `airflow.phlo.localhost` | Airflow | 8080 |
| `superset.phlo.localhost` | Superset | 8088 |
| `minio.phlo.localhost` | MinIO Console | 9001 |
| `minio-api.phlo.localhost` | MinIO API | 9000 |
| `rustfs.phlo.localhost` | RustFS Console | 9001 |
| `rustfs-api.phlo.localhost` | RustFS API | 9000 |
| `seaweedfs.phlo.localhost` | SeaweedFS S3 | 8333 |
| `trino.phlo.localhost` | Trino | 8080 |
| `nessie.phlo.localhost` | Nessie | 19120 |
| `polaris.phlo.localhost` | Polaris | 8181 |
| `clickhouse.phlo.localhost` | ClickHouse | 8123 |
| `grafana.phlo.localhost` | Grafana | 3000 |
| `prometheus.phlo.localhost` | Prometheus | 9090 |
| `loki.phlo.localhost` | Loki | 3100 |
| `clickstack.phlo.localhost` | ClickStack | 8080 |
| `observer.phlo.localhost` | phlo Observer | 8080 |
| `pgweb.phlo.localhost` | pgweb | 8081 |
| `hasura.phlo.localhost` | Hasura | 8080 |
| `postgrest.phlo.localhost` | PostgREST | 3000 |
| `catalog.phlo.localhost` | phlo Catalog | 8085 |
| `openmetadata.phlo.localhost` | OpenMetadata | 8585 |
| `traefik.phlo.localhost` | Traefik Dashboard | (internal) |

## Proxy-only mode & multiple lakehouses

To omit direct host port bindings for browser-only web UI pages (Observatory, Grafana, Prometheus, pgweb, and the ClickStack UI) while keeping every service called by host commands (Dagster, Airflow, Superset, OpenMetadata, Trino, Nessie, MinIO, ClickHouse, PostgreSQL) reachable directly:

```bash
phlo services init --profile proxy --proxy-only
```

Observatory is then at `http://observatory.phlo.localhost`, and its links to the other pages use their names too. `phlo services ports` lists the addresses. Without Traefik in the project, the pages keep their ports.

When running multiple lakehouses on the same machine, use `--port-offset` or `--auto-ports` (which also scopes `TRAEFIK_DOMAIN` to `<project>.phlo.localhost` when unset):

```bash
phlo services init --profile proxy --proxy-only --port-offset 100
```

## Troubleshooting

### Port 80 already in use

If port 80 is already in use on your machine, set a custom port under `env:` in `phlo.yaml` (or pass `--auto-ports`):

```yaml
env:
  TRAEFIK_HTTP_PORT: 8088
```

Then access services with the port: `http://dagster.phlo.localhost:8088`
