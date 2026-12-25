### Added
- phlo: bring back a table after a `DROP`, with its rows, whatever dropped it. `phlo storage dropped` lists them and `phlo storage undrop` brings one back
- phlo-api: `UNDROP TABLE` in the SQL of the Query page and notebooks, and `/api/v1/dropped-tables`
- observatory: **Bring the table back** under a `DROP`, and a list of dropped tables on the Tables page
- phlo-mcp: `list_dropped_tables` and `undrop_table`
- phlo: the `DroppedTableStore` and `CatalogDroppedTables` capabilities, which Iceberg with Nessie, DuckLake and ClickHouse have

### Fixed
- phlo-api: a table could be renamed onto the name of one that needs approval before it is published
