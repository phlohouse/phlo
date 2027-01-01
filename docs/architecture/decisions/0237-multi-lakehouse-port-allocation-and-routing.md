# ADR 0237: Multi-lakehouse port allocation and proxy routing

## Status

Proposed (2027-01-01).

- Decision owner: phlo project maintainers

## Context

Docker Compose isolates containers, networks, and volumes per project, so host TCP ports are the only resource that collides when two lakehouses run on the same computer or beside existing developer tools.

Previously, running a second lakehouse required manually overriding 6–15 `*_PORT` variables in `phlo.yaml`. Enabling `phlo-traefik` did not avoid those collisions because every Traefik-labeled service still published its own host port, each project ran its own project-scoped Traefik on port `80` with `TRAEFIK_DOMAIN=phlo.localhost`, and several web UIs lacked Traefik labels. Overriding ports also left downstream settings such as `PHLO_API_CORS_ORIGINS`, `OBSERVE_HTTP_ENDPOINT`, and PostgREST's OpenAPI proxy URI pointing at default ports. Meanwhile, containerless ("puddle") projects already shared a single host name proxy (`phlo.hostjobs.names`) across multiple running projects using `<service>.<project>.phlo.localhost`.

## Decision

1. **Project-level `ports:` configuration in `phlo.yaml` and `phlo services init`.** Projects can declare `ports.offset` (`--port-offset N`), `ports.auto` (`--auto-ports`), `ports.proxy_only` (`--proxy-only`), and `ports.shared_names` (`--shared-names`). Existing projects without a `ports:` block keep their current static defaults.
2. **Deterministic offset and persisted free-port allocation.** `apply_port_defaults` shifts undeclared `*_PORT` variables by `ports.offset` and, when `ports.auto` is enabled, probes host availability and ports claimed by other existing projects in `${XDG_STATE_HOME:-~/.local/state}/phlo/ports` (so stopped lakehouses are avoided too), allocates free ports only for active services in use (always-on services plus enabled profile services), and persists those chosen `*_PORT` values under `env:` in `phlo.yaml` so rebuilding a running stack never moves its ports or pollutes `phlo.yaml` with unused services. When offset or auto-allocation is active with an ingress service (`provides: ingress`) and `TRAEFIK_DOMAIN` unset, `TRAEFIK_DOMAIN` defaults to `<project>.phlo.localhost`.
3. **Automatic downstream URL and CORS propagation.** `apply_port_defaults` derives `OBSERVE_HTTP_ENDPOINT` from `PHLO_OBSERVER_PORT`, extends `PHLO_API_CORS_ORIGINS` with custom Observatory/API ports and ingress or shared-name hosts, and PostgREST receives `PGRST_OPENAPI_SERVER_PROXY_URI` from `POSTGREST_PORT`.
4. **Proxy-only mode limited to browser-only web UI pages, plus broader label coverage.** `WebPage` declares `browser_only: bool = False`. When `ports.proxy_only` is true and an ingress service is in the stack, `ComposeGenerator` strips direct host port bindings only for ingress-routed `web_page` ports that explicitly opt in with `browser_only: true` (`observatory`, `grafana`, `prometheus`, `pgweb`, `clickstack` UI). Every service that host commands call directly (`dagster`, `airflow`, `superset`, `openmetadata`, `trino`, `nessie`, `minio`, `clickhouse`, `postgres`, `phlo-api`, etc.) keeps its direct host bindings. Remaining HTTP web/API services declare Traefik labels. Pages keep their ports until an ingress is turned on. A stripped page is then found at its ingress name everywhere: its public URL setting (such as `GRAFANA_PUBLIC_URL`) is derived when unset, and `phlo services start`, `phlo services ports` and the links in Observatory use the same address.
5. **Opt-in shared host name proxy for containerized lakehouses.** Setting `ports.shared_names: true` enables `phlo.hostjobs.names` for containerized projects too, letting multiple containerized lakehouses (for example initialized with `--auto-ports --shared-names`) share one user-level proxy on port `80` (falling back to `8880`) at `http://<service>.<project>.phlo.localhost`.
6. **Intra-project duplicate port preflight.** `phlo services start` rejects duplicate host ports configured across stopped services in the same project before calling Docker Compose.

## Consequences

- Two or more lakehouses can run side-by-side on one computer with a single flag (`phlo services init --port-offset 100` or `--auto-ports --shared-names`) instead of hand-editing every service port.
- Traefik stacks can avoid publishing a dozen individual HTTP ports by passing `--proxy-only`.
- Existing single-lakehouse defaults and port numbers remain unchanged.
- Non-HTTP protocols (PostgreSQL, Kafka, ClickHouse native) still require distinct host TCP ports when accessed directly from the host.

## Alternatives considered

- **Renumber every package's default ports out of crowded ranges (`3000`, `4000`, `8080`, `9000`).** Rejected as a breaking change for existing projects, scripts, and documentation, and it still would not prevent two lakehouses from colliding with each other.
- **One global shared Traefik container with unfiltered Docker socket access across all projects.** Rejected because `traefik-docker` intentionally filters container metadata to a single `COMPOSE_PROJECT_NAME` for isolation. Extending the existing user-level `phlo.hostjobs.names` proxy to opt-in containerized projects achieves multi-project named routing without widening any container's Docker socket scope.
