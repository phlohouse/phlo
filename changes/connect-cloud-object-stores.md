### Added
- phlo connect: engine recipes (DuckDB, PyIceberg, Spark, Databricks, Snowflake) for tables in a Google Cloud Storage bucket or an Azure storage container; phlo-gcs and phlo-azure register their stores as connect endpoints

### Fixed
- phlo-nessie: the read-only catalogue warned about `NESSIE_READER_S3_ENDPOINT` when `connect.host` is set even though a bucket outside the stack (the `object_store` block) is reached at its own address; a store inside the stack still gets the warning
- phlo: `phlo connect --reader/--catalog`, `phlo services add/remove` and backup restore regenerated the stack without the project's inline services (`type: inline` in phlo.yaml), so the next start failed with "service has neither an image nor a build context"
