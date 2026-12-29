# phlo-gcs

Keep a phlo project's tables and staged files in a Google Cloud Storage bucket instead of the bundled MinIO.

## Install

```bash
uv add "phlo[gcs]"
# or, for a new project
phlo init my-lake --stack lake --object-store gs://acme-lake/phlo
```

## Configure

One block in `phlo.yaml` selects the bucket. It replaces MinIO and its companions in the generated stack, and every service and package reads the location from it:

```yaml
object_store:
  provider: gcs
  location: gs://acme-lake/phlo   # bucket, and optionally a prefix
  project: acme-analytics         # optional: the Google Cloud project
  endpoint: https://...           # only for an emulator or a private endpoint
  credentials: key                # key (default) or none
```

The credential is a service account's JSON key, kept as a project secret on one line:

```bash
jq -c . service-account-key.json | phlo secrets set GCS_SERVICE_ACCOUNT_KEY --stdin
```

`credentials: none` sends no credentials, for an emulator or a bucket anyone may write. The bucket runs outside the stack: phlo renders no container for it and never creates or deletes it. `phlo doctor` checks it exists and accepts the key.

## What it provides

- Service `gcs` (external): fills the stack's `object_store` role (location, endpoint, project, key file) for Nessie, Trino, Dagster and the API.
- Capability `object_store` named `gcs`: PyIceberg, delta-rs and DuckDB file access, complete object listings for orphan-file maintenance, and the `phlo doctor` access check.

See the guide [Keep tables in your own bucket](../../docs/guides/keep-tables-in-your-bucket.md) and [ADR 0120](../../docs/architecture/decisions/0120-object-stores-beyond-s3.md).
