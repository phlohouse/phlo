### Fixed
- tests: the ClickStack live test looks for run logs under the Dagster services' own names, which they have reported since services stopped all calling themselves `phlo`; the DuckDB-reads-Iceberg integration test gives the catalog the local MinIO credentials instead of failing on a missing secret
