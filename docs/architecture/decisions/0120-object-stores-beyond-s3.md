# ADR 0120: Object stores beyond S3

## Status

Accepted (2026-12-12).

- Decision owner: Phlo project maintainers
- Extends [ADR 0117](0117-object-store-outside-the-stack.md), which put the object store in one `phlo.yaml` block and covered S3.

## Context

ADR 0117 made the object store a `phlo.yaml` choice, but every consumer still spoke S3: Nessie and Trino were configured with S3 settings, PyIceberg and delta-rs with S3 keys, DuckDB with an S3 secret, and orphan-file inventory listed with ListObjectsV2. Google Cloud Storage (and later Azure) needs its own settings in each of those places, and none of them may learn about a particular provider package: plugins never import each other.

## Decision

1. **Optional role keys.** A service manifest may write `{{object_store.key?}}`. When the bound provider does not declare the key, the setting is dropped: the mapping entry, the list item, or a whole config or secret together with its compose mount. A plain `{{object_store.key}}` that is not declared still fails, so a service that only speaks S3 (Polaris, Airbyte) is refused with a store that is not S3 rather than started half configured. Nessie, Trino and Dagster mark their S3-only settings optional and add the Google Cloud Storage ones (`gcs_endpoint`, `gcs_auth_type`, `gcs_project_id`, `gcs_key_file`, `gcs_key`) the same way.
2. **The warehouse URL picks the client path.** Phlo code that reaches table files (Iceberg, Delta, Nessie's catalogue helpers, DuckDB) keeps using S3 settings for an `s3://` warehouse. For any other scheme it asks `phlo.plugins.object_store.object_store_clients()`, which returns the selected provider when it implements `ObjectStoreClients` (`pyiceberg_properties`, `delta_storage_options`, `filesystem_options`) and fails closed when none does.
3. **DuckDB reads through a registered filesystem.** `EngineAttachment.filesystems` names an fsspec filesystem and its options; the DuckDB engine registers it before attaching. A separate DuckDB process cannot receive a Python filesystem, so `setup_statements` refuses such an attachment instead of producing SQL that cannot read the bucket.
4. **Orphan inventory through the provider's own paging.** A provider that implements `ListableObjectStore.list_page` gives Iceberg's orphan-file maintenance a complete listing with continuation evidence, under the same fail-closed rules as the S3 listing. A provider without it yields an incomplete inventory, so nothing is deleted.
5. **Trino catalogue files per protocol.** For a store that is not S3, `phlo services init` writes Trino's catalogue property files with the S3 file system settings swapped for that protocol's (`fs.gcs.enabled` and its settings). A protocol Trino cannot read is refused when the stack is generated.
6. **Credentials stay project secrets.** `phlo-gcs` takes one service account JSON key (`GCS_SERVICE_ACCOUNT_KEY`), mounted into each service as a file only that service's user can read, or `credentials: none` for an emulator or a public bucket. The machine's application default credentials are not used, so a project behaves the same wherever it runs.
7. **Azure is addressed by its location alone.** `phlo-azure` takes `abfss://<container>@<account>.dfs.core.windows.net[/<prefix>]` and derives every endpoint from it; there is no endpoint setting, because Trino builds `https://<account>.dfs.<suffix>` itself and cannot be pointed elsewhere. The credential is the storage account's shared key (`AZURE_STORAGE_ACCOUNT_KEY`): Trino's entrypoint exports it from a mounted file, Nessie receives it through its secret environment. The `object_store` role gains `azure_account`, `azure_endpoint_suffix`, `azure_blob_endpoint`, `azure_auth_type`, `azure_key_file` and `azure_key`. Only Azure's public cloud is accepted: delta-rs cannot address a sovereign cloud's `abfss://` host, and a store that half works is refused instead.

## Consequences

- Verified in a fresh project against fake-gcs-server with a service account key and a stand-in token server: ingestion, Trino and DuckDB reads, `phlo doctor`, complete orphan inventory and no MinIO rendered. Delta tables were verified against an emulator that serves Cloud Storage's XML API, which fake-gcs-server does not. It has not run against a Google Cloud account.
- Sling's own `gs` connection needs a key file on Google's endpoint; elsewhere Sling loads are staged and committed by phlo.
- phlo-transform's out-of-process DuckDB sessions cannot read a bucket that is not S3.
- Azure uses the same keys, clients and listing protocol. It is verified in a fresh project against Azurite serving HTTPS under Azure's own host names on the stack's network (network aliases, a certificate from the stack's CA, `--tls`), so nothing in the project points at an emulator. It has not run against an Azure account.
- Azure sign-in with a Microsoft Entra service principal or a SAS token is not supported yet; each consumer (Trino, Nessie, PyIceberg, delta-rs, adlfs) has its own setting for it and none can be checked against Azurite.

## Alternatives considered

- **S3 interoperability (HMAC keys) for Google Cloud Storage.** Rejected: it needs a second credential type, does not cover Azure, and several clients mishandle it.
- **Application default credentials.** Rejected: the identity would depend on the machine, and containers would need the host's credential files.
- **A provider-specific branch in each consumer.** Rejected: plugins never import each other, and each new store would touch every consumer.
