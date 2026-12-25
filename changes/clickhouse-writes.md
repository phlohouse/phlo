### Added
- phlo-clickhouse: a column that the asset's schema gains is added to its table

### Fixed
- phlo-clickhouse: a merge put its keys into SQL as text, so some keys broke the load or deleted other rows, and long loads failed. Keys now stay in a table
- phlo-clickhouse: a load that ClickHouse refuses no longer deletes the rows it was going to replace
- phlo-clickhouse: columns that may be empty are `Nullable`. An empty number was stored as 0, and an empty text or time failed the load
- phlo-clickhouse: decimals, lists, structs, times and dates before 1970 load. A value that a column cannot hold is refused and not changed
- phlo-clickhouse: `partition_spec` follows its transform, so `("ts", "day")` makes a partition per day
- phlo-clickhouse: the Query page and notebooks read every database of the project, not only `CLICKHOUSE_DB`
- phlo-clickhouse: retention refuses text dates that do not start like `2026-12-01`, which it compared as text
- phlo-clickhouse: dropped tables that cannot come back are not listed
- phlo-clickhouse: a table preview names its column types

### Changed
- phlo-clickhouse: new tables keep decimals as `Decimal` and dates as `Date32`. In an older table, dates stay `Date`; a decimal column is `String` there, and the load says which `ALTER TABLE` changes it

### Removed
- phlo-clickhouse: `CLICKHOUSE_HTTPS_PORT`, `CLICKHOUSE_TLS_CERT_FILE`, `CLICKHOUSE_TLS_KEY_FILE`, `CLICKHOUSE_MAX_MEMORY_USAGE` and `CLICKHOUSE_MAX_SERVER_MEMORY_USAGE_RATIO`, which did nothing
