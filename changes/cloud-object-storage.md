### Added
- phlo: `object_store:` block in `phlo.yaml` keeps tables in a bucket outside the stack and replaces MinIO everywhere; `phlo init --object-store URL --region R`; `phlo doctor` checks the bucket
- phlo-s3: Amazon S3 and S3-compatible services as the project's object store (new package, `phlo[s3]`)

### Changed
- phlo-nessie, phlo-trino, phlo-dagster, phlo-polaris, phlo-airbyte, phlo-iceberg, phlo-delta: object store location, region and addressing come from the `object_store` role instead of MinIO's fixed `s3://lake`, `us-east-1` and path-style values

### Fixed
- phlo: services declared inline in `phlo.yaml` now start with a plain `phlo services start` when the local Observatory is set up, and `phlo services ports` lists them
- phlo: a published port without a host port (`127.0.0.1::4566`) no longer stops `phlo services start`
