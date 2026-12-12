### Added
- phlo-azure: Azure Storage (Data Lake Storage Gen2 or Blob Storage) as the project's object store (new package, `phlo[azure]`); `phlo init --object-store abfss://container@account.dfs.core.windows.net/prefix`
- phlo: `abfss://` object store locations; Trino and Nessie read an Azure container with the account's shared key

### Fixed
- phlo-duckdb: with TLS on, DuckDB could not reach Nessie's Iceberg catalogue over HTTPS (it ignores SSL_CERT_FILE); it now trusts the stack's CA bundle
