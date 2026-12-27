### Changed
- phlo-duckdb: a query on the Query page, in a notebook or from an agent starts sooner. The next two
  DuckDBs wait with their extensions loaded and nothing attached, and each still serves one statement
- phlo-duckdb, phlo-ducklake: the API answers others while DuckDB loads its extensions
