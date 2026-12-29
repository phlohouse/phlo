### Fixed
- phlo-dagster, phlo-airflow: with TLS on, every orchestrator container gets the object store's TLS `S3_ENDPOINT`, so WAP runs no longer fail with `ICEBERG_INVALID_METADATA` when dbt reads the lake (#1601)
- phlo-trino, phlo-nessie, phlo-polaris: run and generated Trino catalogues take `s3.endpoint` from Trino's own `S3_ENDPOINT`, as the main `iceberg` catalogue does, so they can't drift from it
- phlo-airbyte: with TLS on, Airbyte reaches MinIO over HTTPS and trusts the stack CA through the JVM truststore
