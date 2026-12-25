### Added

- A Kafka consumer can use several columns as its unique key when the table store merges on them together. phlo-iceberg does. With another store, the consumer now says so before it loads anything.

### Changed

- phlo-iceberg: a merge refuses rows whose key is null, and names the column and the number of rows. A UUID column can't be a merge key and is refused by name.
- phlo-iceberg: a log warning says when a table keeps a partitioning other than the one its asset now asks for.

### Fixed

- `phlo migrate tables --replace` loads the new rows before it drops the old table, so a load that fails leaves the table as it was. It also takes over columns that were added or removed.
- phlo-iceberg: a table of 100 columns or more is partitioned by the column you name. It could be partitioned by another one.
- phlo-iceberg: a table that has a `ts_day` column can be partitioned by the day of `ts`.
- phlo-iceberg, phlo-trino: tidying, compacting and expiring work for a table whose name has a hyphen or starts with a digit.
- phlo-kafka: when one batch holds a key twice, the last record wins. The batch used to fail.
