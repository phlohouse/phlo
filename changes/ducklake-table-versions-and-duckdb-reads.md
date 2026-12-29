### Changed
- phlo-duckdb: answer read-only queries, table previews and quality checks about
  150 ms sooner each, by keeping DuckDB's extensions loaded between them

### Fixed
- phlo-ducklake: recording a load no longer gets slower as the lakehouse's history
  grows; finding a table's latest version read every snapshot of the lakehouse
- phlo-ducklake, phlo-duckdb: reads and writes in one process no longer block each other for
  five seconds in a SQLite catalogue, after which one of them failed
- phlo-ducklake: a table, view, database or secret created inside DuckDB itself,
  rather than in the lakehouse, is gone when the operation ends
