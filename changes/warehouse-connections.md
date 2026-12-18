### Added
- phlo: `connections:` in `phlo.yaml` names warehouses and other outside databases once, with credentials from project secrets; `phlo connections list` checks them and `phlo connections test` connects (ADR 0134)
- phlo-snowflake: Snowflake as a `connections:` type, signed in with a programmatic access token, a key pair or a password
- phlo-bigquery: new package; BigQuery as a `connections:` type, signed in with a service account key or, when asked, the environment's Google credentials
- phlo-databricks: new package; a Databricks SQL warehouse as a `connections:` type, signed in with a personal access token or a service principal
- phlo-sling: `source_conn`, `target_conn` and `phlo sling run` take a `connections:` name; `connection://<name>/<schema>` export destinations load outputs into warehouse tables
- phlo-testing: warehouse emulators (fakesnow, goccy's BigQuery emulator, a DuckDB-backed Databricks SQL warehouse) served under the vendors' host names, and a shared live round trip

### Fixed
- phlo: extra CA certificates in `.phlo/certs/*.crt` now join the TLS trust bundle and Java truststore every service uses, so the API trusts a corporate proxy's CA like the Dagster containers do
- phlo-sling: `phlo sling run` now carries a connection's `use_bulk: false` into writes, as replications already did, so a warehouse without stage rights no longer fails on the bulk load
- phlo-sling: Sling's first-use binary download notice goes to stderr, so it no longer breaks `--json` output such as `phlo exports deliver --json`
