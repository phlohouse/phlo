### Added
- phlo-ducklake: `phlo migrate schema` plans and applies changes to DuckLake
  tables, so also on a puddle and a pond. All changes of a plan are one snapshot
- phlo-clickhouse: `phlo migrate schema` works for ClickHouse tables

### Fixed
- phlo: a migration plan never drops the columns that a load adds itself. It
  did for Delta tables, and for Iceberg tables with change tracking
- phlo: `phlo migrate schema` names a table that does not exist, or a schema
  that cannot be read, instead of printing a traceback
