### Added
- phlo-delta: enforce retention on Delta tables (age-based delete, and vacuum for `snapshots`)
- phlo-clickhouse: enforce retention on ClickHouse tables with a synchronous delete; no history is kept, so `snapshots` needs no extra step
- phlo: a retention policy can name the table store that holds its table with `store`, so projects that write to several stores retain each table where it lives
