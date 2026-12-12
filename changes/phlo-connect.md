### Added
- phlo: add `phlo connect` and the Observatory Connect page: values, steps and snippets for Power BI, Tableau, Looker, Metabase, DBeaver, JDBC, Python, DuckDB, PyIceberg, Spark, Databricks and Snowflake, from `connect_endpoint` and `connect_client` capabilities
- phlo-trino: add an opt-in read-only `phlo-reader` query identity (`phlo connect --reader on`)
- phlo-nessie: add an opt-in read-only Iceberg REST catalogue for engines outside the stack (`phlo connect --catalog on`)
- phlo-s3: offer the project's bucket to engines outside the stack; Snowflake reaches an AWS bucket through an IAM role

### Fixed
- phlo-trino: serve the stack certificate to clients that send no TLS server name, so JDBC and ODBC drivers can verify Trino
- phlo: recreate services when a rotated secret reaches them only through a Compose config, so `phlo secrets rotate` of query passwords takes effect
- phlo-api: install the stack's object store package (MinIO, RustFS or S3) so the API can describe it
- phlo-observatory: show the detail pane on narrow screens on the Metrics semantic layer page
