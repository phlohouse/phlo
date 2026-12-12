# ADR 0117: Object store outside the stack

## Status

Accepted (2026-12-12).

- Decision owner: Phlo project maintainers
- Builds on the service roles of [ADR 0089](0089-local-stack-ducklake-duckdb.md) (`uses:`) and the capability defaults in `phlo.yaml`.

## Context

Every lakehouse project kept its tables in the bundled MinIO container. Companies that adopt phlo already run a bucket (S3 above all) and want their tables there, with the stack beside it. MinIO's `s3://lake` bucket, its endpoint, `us-east-1` and path-style requests were written into service manifests, Trino catalog files, Polaris bootstrap and package settings, so swapping the store meant editing all of them.

## Decision

1. **One `phlo.yaml` block chooses the store.** `object_store: {provider, location, ...}` names the provider and where data lives (`s3://bucket/prefix`). The provider's own keys (region, endpoint, addressing) sit in the same block and are validated by the provider package. Credentials are project secrets, never block settings.
2. **The block replaces every other object store provider.** Service selection drops the other providers of the `object_store` role and anything that depends on or is a companion of them (MinIO and its setup), and selects the provider as the `object_store` capability default. Setting both the block and `capabilities.defaults.object_store` is refused.
3. **External services.** A service manifest may declare `external: true`: it provides roles but renders no container and is never a `depends_on` target. `provides_generator` lets the plugin compute role values from `phlo.yaml`.
4. **Neutral addressing.** The `object_store` role carries `protocol`, `root`, `region`, `path_style`, `endpoint`, `tls_endpoint` and credentials. Nessie, Trino, Dagster, Polaris and Airbyte read them from the role; phlo code reads `phlo.config.object_store.object_store_addressing()`, which takes the container environment first, then the selected capability's `addressing()`, then the bundled MinIO layout. A provider selected in `phlo.yaml` but not installed fails closed instead of falling back to MinIO.
5. **Phlo never creates or deletes an outside bucket.** An optional `check_access()` on the provider lets `phlo doctor` report a missing bucket, refused credentials or an unreachable endpoint. Backups record that table files live outside the stack and say so.
6. **One package per protocol.** `phlo-s3` covers Amazon S3 and S3-compatible services (`endpoint`, `path_style`); `phlo init --object-store URL --region R` adds its extra and writes the block.

## Consequences

- Verified against an S3 emulator (LocalStack) in a fresh project: ingestion, Trino and DuckDB reads, Delta writes, and no MinIO rendered. It has not run against an AWS account.
- The catalogue records full file paths, so changing `location` later does not move existing tables.
- Stores with another protocol (GCS, Azure) need per-protocol settings in Nessie and Trino; they follow as their own packages on the same block.

## Alternatives considered

- **Point MinIO's settings at the outside bucket.** Rejected: it keeps a MinIO-named surface, still renders its setup container, and cannot express region or virtual-hosted addressing.
- **Environment variables per service.** Rejected: plug and play needs one choice, not a pile of variables that must agree.
- **Create the bucket on start.** Rejected: an outside bucket's lifecycle, policy and cost belong to its owner.
