# Keep tables in your own bucket

By default Phlo runs its own file storage, MinIO, on your machine and keeps your tables there. This guide keeps them in a cloud bucket instead. Phlo only writes files into the bucket. It never creates or deletes the bucket itself.

You can use Amazon S3, any service that works like S3, [Google Cloud Storage](#google-cloud-storage) or [Azure Storage](#azure-storage). The steps below are for S3.

Decide before you load data. [You cannot easily change it later](#change-buckets-later).

## Before you start

- A bucket. Give Phlo a folder in it that nothing else uses.
- An access key that may list, read, write and delete files in that folder.
- A project on the `lake` stack, which is what `phlo init` makes unless you choose another. For a puddle or a pond, follow [Keep the data in a bucket](run-a-puddle-or-pond.md#keep-the-data-in-a-bucket) instead.

## 1. Create the project

```bash
uvx --python 3.14 --from "phlo[defaults] @ git+https://github.com/phlohouse/phlo" phlo init my-lake --object-store s3://acme-lake/phlo --region eu-west-2
cd my-lake
uv sync
uv run phlo secrets set S3_ACCESS_KEY_ID
uv run phlo secrets set S3_SECRET_ACCESS_KEY
```

The two `secrets set` commands ask for your access key and store it outside `phlo.yaml`. The first command adds this to `phlo.yaml`:

```yaml
object_store:
  provider: s3
  location: s3://acme-lake/phlo
  region: eu-west-2
```

For a project you already have, run `uv add "phlo[s3]"`, add the same lines to `phlo.yaml` yourself, and set the two secrets.

## 2. Check the bucket

```bash
uv run phlo doctor
```

The Project section says whether Phlo can use the bucket, and if not, why: it does not exist, the key is refused, or your machine cannot reach it.

## 3. Start the services

```bash
uv run phlo services init
uv run phlo services start
```

MinIO is no longer started, and everything reads and writes your bucket. `phlo services init` lists it under "Outside the stack".

In the bucket, `warehouse/` holds your tables and `stage/` holds files that are on their way into a table.

## S3-compatible services

For Cloudflare R2, Wasabi, Ceph or a MinIO server of your own, add its address as `endpoint`:

```yaml
object_store:
  provider: s3
  location: s3://acme-lake/phlo
  endpoint: https://storage.example.com
  # region defaults to us-east-1 with an endpoint
  # path_style defaults to true with an endpoint, false on AWS
```

| Setting | Required | Default |
| --- | --- | --- |
| `location` | yes | none: `s3://bucket` or `s3://bucket/prefix` |
| `region` | on AWS | `us-east-1` when `endpoint` is set |
| `endpoint` | no | `https://s3.<region>.amazonaws.com` |
| `path_style` | no | `true` with `endpoint`, `false` on AWS (virtual-hosted requests) |

Phlo's containers must be able to reach the address, so do not use `localhost`. If only the containers can reach it, `phlo doctor` shows a warning you can ignore.

## Google Cloud Storage

```bash
uvx --python 3.14 --from "phlo[defaults] @ git+https://github.com/phlohouse/phlo" phlo init my-lake --object-store gs://acme-lake/phlo
cd my-lake
uv sync
jq -c . service-account-key.json | uv run phlo secrets set GCS_SERVICE_ACCOUNT_KEY --stdin
```

You need the JSON key file of a service account with the Storage Object Admin role on the bucket. `jq -c` puts the key on one line, because a secret must be one line. This is added to `phlo.yaml`:

```yaml
object_store:
  provider: gcs
  location: gs://acme-lake/phlo
  project: acme-analytics   # optional
```

| Setting | Required | Default |
| --- | --- | --- |
| `location` | yes | none: `gs://bucket` or `gs://bucket/prefix` |
| `project` | no | the key's own project |
| `endpoint` | no | `https://storage.googleapis.com` |
| `credentials` | no | `key`: sign requests with `GCS_SERVICE_ACCOUNT_KEY`. `none` sends no credentials, for an emulator or a bucket anyone may write. |

Phlo uses only this key. It does not use Google credentials it finds on your machine, so the project works the same everywhere.

For a local emulator such as [fake-gcs-server](https://github.com/fsouza/fake-gcs-server), set `endpoint` to its address on the stack's network and `credentials: none`. Iceberg tables, Trino, Nessie and DuckDB work against fake-gcs-server. Delta tables do not: delta-rs uploads through Cloud Storage's XML API, which fake-gcs-server does not serve, so Delta on an emulator needs one that does.

What differs from S3:

- You cannot use the Polaris catalog. Use Nessie, the default.
- [Phlo Transform](transform-with-phlo-transform.md) cannot use DuckDB with this bucket.

## Azure Storage

```bash
uvx --python 3.14 --from "phlo[defaults] @ git+https://github.com/phlohouse/phlo" phlo init my-lake --object-store abfss://lake@acmedata.dfs.core.windows.net/phlo
cd my-lake
uv sync
az storage account keys list --account-name acmedata --query '[0].value' -o tsv \
  | uv run phlo secrets set AZURE_STORAGE_ACCOUNT_KEY --stdin
```

In the location, `lake` is the container, `acmedata` the storage account and `phlo` a folder. The last command reads one of the account's two access keys and stores it. An account with a hierarchical namespace (Data Lake Storage Gen2) is best, and plain Blob Storage works too. This is added to `phlo.yaml`:

```yaml
object_store:
  provider: azure
  location: abfss://lake@acmedata.dfs.core.windows.net/phlo
```

There is nothing else to set.

What differs from S3:

- Only the public Azure cloud (`core.windows.net`) works, not the government or China clouds.
- You need an account key. Microsoft Entra service principals and SAS tokens do not work yet.
- You cannot use the Polaris catalog. Use Nessie, the default.
- [Phlo Transform](transform-with-phlo-transform.md) cannot use DuckDB with this container.

For a local emulator, run [Azurite](https://github.com/Azure/Azurite) on the stack's network under Azure's own host names (`devstoreaccount1.blob.core.windows.net` and `devstoreaccount1.dfs.core.windows.net` as network aliases), serving HTTPS with a certificate signed by the stack's CA (`phlo services init --tls`), and use Azurite's development key. Trino only talks HTTPS to `<account>.dfs.<suffix>`, so an emulator on another address does not work. `packages/phlo-azure/tests/test_live_azure.py` sets this up. Azurite answers Trino's hierarchical-namespace check as if the account had one but does not serve the Data Lake API, so Trino's Delta catalogue cannot create schemas or find Delta logs on Azurite; Iceberg tables, Nessie, DuckDB and delta-rs work.

## Backups

`phlo backup` does not copy the files in your bucket. Turn on versioning or replication for the bucket itself. To restore a Phlo backup, the bucket must still hold the files it had when the backup was made.

## Change buckets later

If you change `location`, or go back to MinIO, only new tables use the new place. Existing tables still point at their files in the old bucket, so keep it.
