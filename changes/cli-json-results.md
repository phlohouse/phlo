### Added
- phlo: `--json` now gives its own structured result on about 90 more commands (secrets, services, config, env, test, authz, compliance, contracts, migrate, schema, lineage, branch merge, catalogue, transform, dbt, hasura, fivetran, sling, openmetadata, postgrest, clickhouse, clickstack, duckdb), where it used to return the printed text as `data.output`
- phlo: a command that prints a tool's output and then a result (`services start`, `dbt run`) is read as that result, with the tool's output reported as `warnings`

### Fixed
- phlo: `lineage export` and `lineage column` commands now exit 1 with a recovery step when the lineage graph is empty or no lineage database is configured, as their help already said
- phlo: `schema validate` reports a file it cannot load, or one with no schemas, as an error with a recovery step
