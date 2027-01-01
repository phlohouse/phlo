### Changed
- development: enforce the test `tempfile`, tautological assertion, and global
  time-patch bans with ast-grep rules
- development: reject checks for a tool by its name, Dagster test contexts and
  SQLite connections that stay open, and YAML read without phlo's own reader
- traefik: declare the `ingress` role, which sign-in and `phlo services ports`
  look for in place of the service's name
- clickhouse: say itself how dbt connects to it, in place of phlo-dbt
- dbt: `DbtRuntimeConfig(engine_type="clickhouse")` made by hand needs an
  `engine_output`; `resolve_dbt_runtime_config()` fills it in
- transform: `phlo transform translate --from` lists `dbt`, the one value it
  takes

### Fixed
- dbt: refuse a query engine that no installed package describes to dbt, in
  place of writing it a profile with Trino's fields
