# phlo-azure

Keep a phlo project's tables and staged files in an Azure storage container instead of the bundled MinIO.

## Install

```bash
uv add "phlo[azure]"
# or, for a new project
phlo init my-lake --stack lake --object-store abfss://lake@acmedata.dfs.core.windows.net/phlo
```

## Configure

One block in `phlo.yaml` selects the container. It replaces MinIO and its companions in the generated stack, and every service and package reads the location from it:

```yaml
object_store:
  provider: azure
  # container, storage account, and optionally a prefix
  location: abfss://lake@acmedata.dfs.core.windows.net/phlo
```

The credential is one of the storage account's access keys, kept as a project secret:

```bash
az storage account keys list --account-name acmedata --query '[0].value' -o tsv \
  | phlo secrets set AZURE_STORAGE_ACCOUNT_KEY --stdin
```

The storage account should have a hierarchical namespace (Azure Data Lake Storage Gen2); a plain Blob Storage account works too. Only Azure's public cloud (`core.windows.net`) is supported. The container lives outside the stack: phlo renders no container for it and never creates or deletes it. `phlo doctor` checks it exists and accepts the key.

## What it provides

- Service `azure` (external): fills the stack's `object_store` role (location, account, blob endpoint, key) for Nessie, Trino, Dagster and the API.
- Capability `object_store` named `azure`: PyIceberg, delta-rs and DuckDB file access, complete object listings for orphan-file maintenance, and the `phlo doctor` access check.

See the guide [Keep tables in your own bucket](../../docs/guides/keep-tables-in-your-bucket.md) and [ADR 0120](../../docs/architecture/decisions/0120-object-stores-beyond-s3.md).
