### Fixed
- tests: the DuckDB-reads-Iceberg integration test also works when `MINIO_ROOT_PASSWORD` is set but empty; it sets the credential on the catalog's settings instead of through the environment
