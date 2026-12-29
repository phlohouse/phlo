### Added
- phlo: `phlo connect` and the Connect page give steps for Power BI, Tableau, Metabase, DBeaver, JDBC and Python on a puddle and a pond, where they read the DuckLake with DuckDB
- phlo: a package can add a way to connect to a tool that phlo already knows, with `ClientRoute`

### Changed
- phlo: a tool that cannot connect says what it needs and what would make it possible, instead of only that the stack has no Trino
- phlo-ducklake: the connection details warn that roles, hidden columns and row rules do not apply to tools that open the lakehouse's files
- phlo-api: `GET /api/v1/connect` has `advice` for each tool that cannot connect

### Fixed
- phlo-ducklake, phlo-duckdb: secrets that a person saved for their own DuckDB no longer load into phlo's connections, where they made every operation start a new DuckDB
