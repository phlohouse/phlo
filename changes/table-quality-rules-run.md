### Fixed
- phlo, phlo-pandera: `@phlo.quality.rules(table="raw.events", ...)` and `@phlo.quality.pandera` attach to the asset that writes the table, so they run with it. They used to attach to an asset named after the table, which nothing builds for an ingested table, so the rules never ran. Pass `asset_key` to choose the asset yourself
- phlo-pandera: checks on one partition of an ingested table no longer fail with a Trino type mismatch on `_phlo_partition_date`
- phlo-pandera: `accepted_values` and `CustomSQLCheck` work in the default stack; the package now installs DuckDB, which they run on
- phlo-pandera: the run log says which check failed and why, and why a check could not read its table
