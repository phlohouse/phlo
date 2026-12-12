# Keep tables in your own bucket

This guide keeps a project's table files and staged files in a bucket you already run, instead of the MinIO container that a plain `phlo init` starts. The bucket stays outside the stack: phlo renders no container for it, never creates it, and never deletes it.

Supported today: Amazon S3 and S3-compatible services (`phlo-s3`).

## Before you start

- The bucket exists. Phlo writes under the location you give it and expects nothing else there.
- You have an access key whose identity may list, read, write and delete objects under that location.
- The project uses a stack that keeps tables in an object store (the default lakehouse stack: Iceberg, Nessie, Trino). The DuckLake stack keeps tables on local disk and has no object store.

## 1. Create the project

```bash
phlo init my-lake --object-store s3://acme-lake/phlo --region eu-west-2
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

## Backups

`phlo backup` copies the stack's own volumes. Table files in your bucket are not in a backup: the backup manifest records the bucket and `phlo backup` says so. Keep them with the bucket's own versioning or replication. Restoring a backup needs the bucket to still hold the files its catalogue refers to.

## Change buckets later

The catalogue records each table file by its full path, so changing `location` (or removing the block to go back to MinIO) leaves existing tables pointing at the old bucket. Choose the bucket when you create the project. New tables land in the new location; existing ones still point at the old one.
