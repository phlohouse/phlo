### Changed
- phlo-dlt: the incremental cursor of a dlt source is kept in the project under `.phlo/state/dlt/`, so it survives a new container or a move to another stack. The first run after upgrading reads an incremental source from its start, so an append table gets those rows again
- phlo: `phlo migrate tables` says that views are not copied, and the DuckLake guide lists what moves to the lakehouse stack, what stays behind, and how to move back

### Added
- phlo-delta, phlo-clickhouse: runs record the state of the table they write, and a dropped table is recognised, as on Iceberg and DuckLake

### Fixed
- phlo-dagster: `phlo dev` keeps its runs and loaded partitions in `.phlo/state/dagster/` unless `DAGSTER_HOME` is set, instead of deleting them when it stops
- phlo-dlt: a load that fails validation no longer moves the incremental cursor, which made the next run skip the rejected rows
- phlo-dlt, phlo-pandera: `datetime` schema columns no longer fail validation because the staged values have another time unit or a UTC zone
- phlo-pandera: quality rules on an unpartitioned table no longer fail by comparing a text partition column with a date
- phlo-files: a run whose table is missing reads every file again instead of reporting success with nothing loaded
- phlo: `phlo duckdb portability` reports `left()`, `right()` and models that output a bare `TIMESTAMP`, which Trino or Iceberg refuse
- phlo-trino: an access policy that uses `left()` or `right()` is refused when it is generated, instead of breaking every query on the table
