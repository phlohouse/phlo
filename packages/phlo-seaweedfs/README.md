# phlo-seaweedfs

SeaweedFS object storage for Phlo (preview).

## Description

Runs [SeaweedFS](https://github.com/seaweedfs/seaweedfs) (Apache 2.0) as the
stack's S3 object store. `weed mini` runs the master, volume server, filer and
S3 gateway as one process and creates the `lake` bucket when it starts, so
there is no setup service. It holds Iceberg table data, staged files and
backups, like MinIO or RustFS.

## Use it in place of MinIO

```yaml
# phlo.yaml
services:
  enabled: [seaweedfs]
```

Then `phlo services init` (it generates `SEAWEEDFS_SECRET_KEY`) and
`phlo services start`. Trino, Nessie, Dagster and the other object-store
consumers read the `object_store` role, so nothing else changes. MinIO stays the
default for projects that don't do this.

A DuckLake project keeps its data in SeaweedFS the same way, under
`s3://lake/ducklake/`, with no `DUCKLAKE_*` settings.

## Run it without Docker

Install the `weed` binary (`brew install seaweedfs`, or a build from the
[releases page](https://github.com/seaweedfs/seaweedfs/releases)), then:

```bash
phlo services start --native --service seaweedfs
```

The server runs as a process on this machine, keeps its data in
`.phlo/seaweedfs` and listens on 127.0.0.1 only. Tools on the host reach S3 at
`http://127.0.0.1:8333` with `SEAWEEDFS_ACCESS_KEY` and
`phlo secrets get SEAWEEDFS_SECRET_KEY`. `phlo services status` lists it and
`phlo services stop --native` stops it.

## Configuration

| Variable               | Default     | Description                       |
| ---------------------- | ----------- | --------------------------------- |
| `SEAWEEDFS_ACCESS_KEY` | `phloadmin` | S3 access key                     |
| `SEAWEEDFS_SECRET_KEY` | generated   | S3 secret key (a project secret)  |
| `SEAWEEDFS_S3_PORT`    | `8333`      | S3 API port published on the host |

## Unfinished uploads

A process killed while it writes a table leaves parts of an upload behind.
Starting the service gives the `lake` bucket a rule that removes parts older
than a day, and SeaweedFS applies it about five minutes after it starts and
then every 24 hours. Rules you add to the bucket are kept, and if one of them
already clears unfinished uploads in the whole bucket, no rule is added.

## Security

Every S3 request must be signed with these keys. SeaweedFS's own filer and
master APIs have no sign-in: in Docker they stay on the stack's network, and
the native server binds them to 127.0.0.1 (ports 8888, 9333, 9340, 12535 and
the same plus 10000 for gRPC). Anonymous usage reporting, WebDAV, the message
queue, vector search, the admin UI and SeaweedFS's own Iceberg and Lance
catalogues are turned off.

## Entry Points

- `phlo.plugins.services`: `SeaweedfsServicePlugin`
- `phlo.plugins.resources`: `SeaweedfsResourceProvider`
