### Added
- ci: nightly and on-demand live run of every supported optional package in a fresh `phlo init` lakehouse (`.github/workflows/live-packages.yml`): Hasura, PostgREST, Traefik (open and behind sign-in), Superset, RustFS in place of MinIO, ClickHouse, Sling, lineage and the MCP server are started with `phlo services start` and asked to do their job. A package joins the run by shipping a test module marked `pytest.mark.live`
- phlo-testing: `phlo_testing.live` harness for tests that need a real project and running containers

### Changed
- support: phlo-clickhouse, phlo-rustfs, phlo-superset and phlo-mcp move from preview to supported optional, on the strength of their live runs. A supported optional package must now name a live proof the nightly runs

### Fixed
- phlo-traefik: `phlo services add traefik` no longer needs sign-in. The ingress depended on oauth2-proxy unconditionally, so it refused to start in a project without `--auth`
- phlo-oauth2-proxy: the sign-in middlewares are declared by the sign-in service, not by phlo-api, so protected routes no longer answer 404 when phlo-api is not running
- phlo-sling: the starter replication written by `phlo sling init` targets the `PHLO_POSTGRES` connection that exists (it named `POSTGRES`), and the MinIO and RustFS connections carry their bucket, which Sling requires
- phlo-lineage: `phlo lineage` commands run from the project folder find the project database through project settings and generated secrets; they read only the process environment and failed on a fresh project
- phlo-clickhouse: the health check asks `127.0.0.1`, not `localhost`. On Docker hosts where `localhost` resolves to IPv6 first the server was reported unhealthy forever and `phlo services start` failed
- phlo: the "host port already in use" error points at `env:` in `phlo.yaml`, not the legacy `.phlo/.env.local`
