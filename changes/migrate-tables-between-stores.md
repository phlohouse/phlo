### Added
- phlo: `phlo migrate tables --from <store>` copies tables between table stores (for example DuckLake to Iceberg), with schemas, NOT NULL columns and partitioning, checking row counts on both sides; stores take part by implementing `TableTransferStore`
- phlo-ducklake, phlo-iceberg: export and import tables for `phlo migrate tables`
- phlo-duckdb: `phlo duckdb portability` flags incremental models with a `unique_key` and no `incremental_strategy`, which dbt-trino appends instead of replacing
