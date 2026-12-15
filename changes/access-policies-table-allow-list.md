### Added
- phlo: `access_policies` entries with `tables` limit a user to allow-listed tables (`schema.table` or `schema.*`); every other table, including ones created later, is closed to that user (#1535)
- phlo-trino: enforces table allow-lists on the main server, keeping masks and row filters on the allowed tables
- phlo-observatory: the Access tab lists the allow-listed users who can and cannot read a table

### Changed
- phlo-duckdb: refuses table allow-lists, since DuckDB has no users to limit
