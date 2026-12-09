### Added
- ci: add a nightly DuckLake stack lane (`run_golden_path.py --stack ducklake`) that runs a fresh `phlo init --stack ducklake` project through dlt ingestion, quality rules, dbt with tests, and queries through the DuckDB CLI, the API and the Observatory Query page

### Changed
- registry: phlo-ducklake and phlo-duckdb move from preview to supported optional packages, backed by the DuckLake stack lane

### Fixed
- phlo-dagster: `phlo status` no longer reports Trino, MinIO and Nessie as down on stacks that do not run them, such as the DuckLake stack
