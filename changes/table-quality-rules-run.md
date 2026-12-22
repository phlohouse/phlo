### Fixed
- phlo, phlo-pandera: `@phlo.quality.rules(table="raw.events", ...)` and `@phlo.quality.pandera` attach to the asset that writes the table, so they run with it. They used to attach to an asset named after the table, which nothing builds for an ingested table, so the rules never ran. Pass `asset_key` to choose the asset yourself
- phlo-pandera: checks on one partition of an ingested table no longer fail with a Trino type mismatch on `_phlo_partition_date`
- phlo-pandera: `accepted_values` and `CustomSQLCheck` work in the default stack; the package now installs DuckDB, which they run on
- phlo-pandera: the run log says which check failed and why, and why a check could not read its table
- phlo-dlt: a failed contract reports how many rows failed, not how many rules they broke, so one row that breaks two rules is no longer "2 of 3 rows failed"
- phlo-trino: a query whose row count Trino does not report is no longer recorded as -1 rows, which `phlo logs` listed as a change in row count
- phlo-iceberg: `phlo migrate schema apply` can rename a column and change whether it accepts nulls. Both used to stop with a Python error. A plan now applies completely or not at all, and a column that holds nulls is refused before it is made required
- phlo-dlt: running a partition again after a column was renamed or removed from its schema no longer fails with `Unexpected columns`. dlt remembered the old column and wrote it into every later load of that partition
