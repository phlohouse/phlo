### Security
- phlo-ducklake: retention writes the files that hold deleted rows again without them, so the
  rows are gone once `snapshots` has passed. Before, the files that the table still read kept them

### Fixed
- phlo-ducklake: a rollback after a column was added, dropped or renamed puts every value in its
  own column, or refuses. Before, it could fail or fill the wrong columns
- phlo-ducklake: `phlo migrate tables --replace` takes over the source's columns when they changed,
  and keeps the old table if the copy fails
- phlo-ducklake: a new column in which every value is empty no longer fixes the wrong type
- phlo-ducklake: deletes, retention, rollbacks, imports and compaction are tried again when
  another writer was faster
- phlo-ducklake: a table is no longer created with a column type that it could never be loaded with
- phlo-ducklake: a column that differs from the table's only in capitals fails the load. Before,
  `drop_extra` stored empty values
- phlo-ducklake: tables with a dot in their name can be moved to another store

### Changed
- phlo-ducklake: a load with an empty merge key is refused. Before, such rows were added again by
  every load
- phlo-ducklake: retention on a text column refuses text that does not start with a date such as
  `2026-12-01`. Before, it could delete recent rows
- phlo-ducklake: warn when `partition_spec` differs from how the table is partitioned
- phlo-duckdb, phlo-ducklake: leave DuckDB's downloaded extensions out of
  backups, which makes each backup of a new puddle about 39 MB smaller
