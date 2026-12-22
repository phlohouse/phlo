# Keep tables in your own bucket

This guide keeps a project's table files and staged files in a bucket you already run, instead of the MinIO container that a plain `phlo init` starts. The bucket stays outside the stack: phlo renders no container for it, never creates it, and never deletes it.

Supported today: Amazon S3 and S3-compatible services (`phlo-s3`), Google Cloud Storage (`phlo-gcs`), and Azure Storage (`phlo-azure`). The steps below use S3; [Google Cloud Storage](#google-cloud-storage) and [Azure Storage](#azure-storage) have what differs.

## Before you start

- The bucket exists. Phlo writes under the location you give it and expects nothing else there.
- You have an access key whose identity may list, read, write and delete objects under that location.
- The project uses a stack that keeps tables in an object store (the default, `lake`: Iceberg, Nessie, Trino). A puddle keeps tables on local disk and a pond in SeaweedFS unless you give them a bucket: see [Run a puddle or a pond](run-a-puddle-or-pond.md#keep-the-data-in-a-bucket).

## 1. Create the project

```bash
uvx --from "phlo[defaults]" phlo init my-lake --object-store s3://acme-lake/phlo --region eu-west-2
cd my-lake
uv sync
uv run phlo secrets set S3_ACCESS_KEY_ID
uv run phlo secrets set S3_SECRET_ACCESS_KEY
```

`--object-store` adds the `s3` extra to the project's `phlo[...]` dependency and writes one block to `phlo.yaml`:

```yaml
object_store:
  provider: s3
  location: s3://acme-lake/phlo
  region: eu-west-2
```

An existing project switches with `uv add "phlo[s3]"` and the same block. The credentials are project secrets, never `phlo.yaml` settings, so `phlo.yaml` can be committed.

## 2. Check the bucket

```bash
uv run phlo doctor
```

The Project section reads the location with the project's credentials and says what is wrong: a bucket that does not exist, credentials the service refuses, or an endpoint this machine cannot reach.

## 3. Start the services

```bash
uv run phlo services init
uv run phlo services start
```

The `object_store` block replaces MinIO and its companions everywhere: they are not rendered, and Nessie, Trino, Dagster, the API and every phlo package read the bucket's location, region, endpoint and addressing from that one block. `phlo services init` lists the bucket under "Outside the stack".

Tables are written under `<location>/warehouse/`, staged files under `<location>/stage/`, and Delta tables under `<location>/warehouse/delta/`.

## S3-compatible services

For a service that speaks the S3 API (Cloudflare R2, Wasabi, Ceph, a MinIO you already run, or an emulator), add its endpoint:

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

The endpoint must be reachable from the stack's containers. An endpoint that only resolves on the stack's network makes `phlo doctor` warn rather than fail, because the check runs on this machine.

## Google Cloud Storage

```bash
uvx --from "phlo[defaults]" phlo init my-lake --object-store gs://acme-lake/phlo
cd my-lake
uv sync
jq -c . service-account-key.json | uv run phlo secrets set GCS_SERVICE_ACCOUNT_KEY --stdin
```

The key is the JSON key of a service account that may list, read, write and delete objects under the location (the Storage Object Admin role on the bucket, or a narrower custom role). `jq -c` puts it on one line, because a project secret holds one line. The block in `phlo.yaml`:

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

Nessie, Trino, Dagster and the API mount the key as a file readable only by the service's own user. Phlo does not use the machine's application default credentials: the key is the one identity everything uses, so a project behaves the same on a laptop and on a server.

For a local emulator such as [fake-gcs-server](https://github.com/fsouza/fake-gcs-server), set `endpoint` to its address on the stack's network and `credentials: none`. Iceberg tables, Trino, Nessie and DuckDB work against fake-gcs-server. Delta tables do not: delta-rs uploads through Cloud Storage's XML API, which fake-gcs-server does not serve, so Delta on an emulator needs one that does.

What differs from S3:

- Sling reaches the bucket directly only on Google's own endpoint with a key. Otherwise Sling loads stage their rows and phlo commits them, which is the default for a replication that names no destination anyway.
- Polaris speaks S3 only, so a project with a Google Cloud Storage bucket uses Nessie.
- DuckDB reads table files through Python's `gcsfs`. Work that hands DuckDB's setup to a separate process (phlo-transform's DuckDB sessions) is refused with a message rather than run without the bucket.

## Azure Storage

```bash
uvx --from "phlo[defaults]" phlo init my-lake --object-store abfss://lake@acmedata.dfs.core.windows.net/phlo
cd my-lake
uv sync
az storage account keys list --account-name acmedata --query '[0].value' -o tsv \
  | uv run phlo secrets set AZURE_STORAGE_ACCOUNT_KEY --stdin
```

The location names the container (`lake`), the storage account (`acmedata`) and, optionally, a prefix. The account should have a hierarchical namespace (Azure Data Lake Storage Gen2); a plain Blob Storage account works too. The key is one of the storage account's two access keys. The block in `phlo.yaml`:

```yaml
object_store:
  provider: azure
  location: abfss://lake@acmedata.dfs.core.windows.net/phlo
```

`location` is the only setting. Trino, Nessie and phlo's own clients build the account's endpoints from it (`https://acmedata.blob.core.windows.net` and `.dfs.`), so there is no endpoint setting. Trino reads the key from a file mounted readable only by its own user; Nessie gets it the same way as its other credentials.

What differs from S3:

- Only Azure's public cloud (`core.windows.net`) is supported. A location in a sovereign cloud is refused, because delta-rs cannot address one yet.
- Phlo signs with the account's shared key. Microsoft Entra service principals and SAS tokens are not supported yet.
- Sling loads stage their rows and phlo commits them.
- Polaris speaks S3 only, so a project with an Azure container uses Nessie.
- DuckDB reads table files through Python's `adlfs`. Work that hands DuckDB's setup to a separate process (phlo-transform's DuckDB sessions) is refused with a message rather than run without the container.

For a local emulator, run [Azurite](https://github.com/Azure/Azurite) on the stack's network under Azure's own host names (`devstoreaccount1.blob.core.windows.net` and `devstoreaccount1.dfs.core.windows.net` as network aliases), serving HTTPS with a certificate signed by the stack's CA (`phlo services init --tls`), and use Azurite's development key. Trino only talks HTTPS to `<account>.dfs.<suffix>`, so an emulator on another address does not work. `packages/phlo-azure/tests/test_live_azure.py` sets this up. Azurite answers Trino's hierarchical-namespace check as if the account had one but does not serve the Data Lake API, so Trino's Delta catalogue cannot create schemas or find Delta logs on Azurite; Iceberg tables, Nessie, DuckDB and delta-rs work.

## Backups

`phlo backup` copies the stack's own volumes. Table files in your bucket are not in a backup: the backup manifest records the bucket and `phlo backup` says so. Keep them with the bucket's own versioning or replication. Restoring a backup needs the bucket to still hold the files its catalogue refers to.

## Change buckets later

The catalogue records each table file by its full path, so changing `location` (or removing the block to go back to MinIO) leaves existing tables pointing at the old bucket. Choose the bucket when you create the project. New tables land in the new location; existing ones still point at the old one.
