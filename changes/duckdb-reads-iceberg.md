### Added
- phlo-iceberg: let DuckDB read Iceberg tables read only through the REST catalog and object store PyIceberg uses, as catalog `iceberg`, so a stack can query the same tables from Trino and DuckDB
- phlo: `EngineAttachment` carries session secrets, a default schema and the remote locations an engine reads (`EngineSecret`)

### Changed
- phlo-duckdb: a locked-down read-only query can reach the attached store's own remote locations and nothing else; a store DuckDB can read but not write says so
