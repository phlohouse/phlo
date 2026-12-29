# phlo-s3

Keep a Phlo project's tables and staged files in an Amazon S3 bucket, or in any S3-compatible service, instead of the bundled MinIO.

## Install

```bash
uv add "phlo[s3]"
# or, for a new project
phlo init my-lake --stack lake --object-store s3://acme-lake/phlo --region eu-west-2
```

## Configure

One block in `phlo.yaml` selects the bucket. It replaces MinIO and its companions in the generated stack, and every service and package reads the location from it:

```yaml
object_store:
  provider: s3
  location: s3://acme-lake/phlo   # bucket, and optionally a prefix
  region: eu-west-2               # required on AWS
  endpoint: https://...           # only for an S3-compatible service
  path_style: true                # default: true with an endpoint, false on AWS
```

Credentials are project secrets:

```bash
phlo secrets set S3_ACCESS_KEY_ID
phlo secrets set S3_SECRET_ACCESS_KEY
```

The bucket runs outside the stack: phlo renders no container for it and never creates or deletes it. `phlo doctor` checks it exists and accepts the credentials.

## What it provides

- Service `s3` (external): fills the stack's `object_store` role (location, endpoint, region, addressing, credentials) for Nessie, Trino, Dagster and the API.
- Capability `object_store` named `s3`: the bucket for phlo's own code (Iceberg and Delta file access, Sling connections, the `phlo doctor` access check).

See the guide [Keep tables in your own bucket](../../docs/guides/keep-tables-in-your-bucket.md) and [ADR 0117](../../docs/architecture/decisions/0117-object-store-outside-the-stack.md).
