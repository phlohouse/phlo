### Added
- phlo-gcs: Google Cloud Storage as the project's object store (new package, `phlo[gcs]`); `phlo init --object-store gs://bucket/prefix`
- phlo: optional `{{role.key?}}` placeholders in service manifests, `ObjectStoreClients` and `ListableObjectStore` provider protocols, and fsspec filesystems on DuckDB engine attachments, so stores that do not speak S3 plug in without changes to Nessie, Trino, Iceberg, Delta or DuckDB

### Fixed
- phlo-iceberg: PyIceberg configuration for AWS virtual-hosted requests was refused because path-style access was required
- phlo-trino: catalogues rendered with TLS pointed at `https://minio:9000` whatever the object store
- phlo-delta: a warehouse outside S3 or local disk was handed to Sling as a local file connection
