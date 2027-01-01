### Added
- phlo: add `ports` configuration (`offset`, `auto`, `proxy_only`, `shared_names`) and `phlo services init` flags (`--port-offset`, `--auto-ports`, `--proxy-only`, `--shared-names`) to run multiple lakehouses side-by-side without host port collisions
- phlo-traefik: add Traefik routing labels across remaining HTTP web UI and API services (`grafana`, `prometheus`, `loki`, `pgweb`, `hasura`, `postgrest`, `polaris`, `rustfs`, `seaweedfs`, `clickstack`, `openmetadata`, `catalog`, `phlo-observer`)

### Fixed
- phlo: detect duplicate host ports across stopped services in the same project during `phlo services start` preflight
- phlo: propagate custom `OBSERVATORY_PORT`, `PHLO_API_PORT`, `PHLO_OBSERVER_PORT`, and Traefik/shared-name hostnames into `PHLO_API_CORS_ORIGINS` and `OBSERVE_HTTP_ENDPOINT`
- phlo-postgrest: derive `PGRST_OPENAPI_SERVER_PROXY_URI` from `POSTGREST_PORT`
- phlo-openmetadata: a custom `OPENMETADATA_PORT` no longer makes the server listen on a port that nothing leads to
