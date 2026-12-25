### Changed
- phlo-duckdb: in a write-audit-publish run on Iceberg, a quality check, table
  export or SQL helper that uses DuckDB now fails, because DuckDB cannot read the
  staged branch. It read the published tables before. Use Trino for these

### Fixed
- phlo: `@phlo.observe(freshness_hours=...)` now makes the table late after that
  many hours without a load, which shows in Observatory and sends an alert.
  Until now the hours were only listed and nothing looked at them
- phlo-duckdb: quality checks in a `phlo try` now read the private copy. They
  read the live tables, so a change that broke a check seemed to pass
- phlo: a check in a `phlo try` whose query engine cannot read the private copy
  now fails and says so, instead of reading the live tables
