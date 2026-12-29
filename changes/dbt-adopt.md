### Added
- phlo-dbt: `phlo dbt adopt` moves an existing dbt project (Snowflake, BigQuery, Databricks, Postgres) into the lakehouse: copies it without credentials or build output, re-points sources and model configs at the lakehouse, ports its SQL to the lakehouse engine and lists what needs a hand rewrite
- phlo-dbt: `phlo dbt portability` checks a dbt project's SQL (or compiled SQL) against the lakehouse engine or any `--to` engines
- phlo: engine-neutral SQL portability check and safe rewrites (`phlo.sql_portability`); query engines may list their function names (`sql_function_names`), and DuckDB does

### Fixed
- phlo-dbt: a dbt project whose model would write over a table one of its sources reads is refused at load instead of replacing the ingested rows
- phlo-duckdb: `phlo duckdb portability` now reports DuckDB date casts of timestamp text, which Trino rejects at run time
- phlo-dlt: an ingestion asset that returns a plain list of rows, a DataFrame or an Arrow table without a pyarrow table schema no longer fails with "Resource name is missing"
- phlo-ducklake: ingestion runs (plain and change-tracking merges) that start together on a new lakehouse no longer fail with "database is locked" or a DuckLake commit conflict, and a failed commit reports its own error instead of "cannot rollback - no transaction is active"
