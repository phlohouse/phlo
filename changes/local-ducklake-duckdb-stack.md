### Added
- phlo-ducklake: DuckLake table store and catalogue (Parquet on local disk, SQLite catalogue by default), with snapshots, schema policies, retention, compaction and Observatory table history
- phlo-duckdb: DuckDB query engine on the selected table store, read-only notebook SQL, dbt-duckdb profiles and `phlo duckdb query|tables|portability`
- phlo: `phlo init --stack ducklake` and the `phlo[ducklake]` extra for a project with no storage services; service manifests can declare optional roles with `uses:`

### Changed
- phlo: capability discovery registers resource providers before asset providers
- phlo-dbt: a generated profile follows the selected query engine and a changed profile re-parses the manifest; a user's own profile is still kept
- phlo-api: asset previews use the selected engine's read-only path when it is not Trino
