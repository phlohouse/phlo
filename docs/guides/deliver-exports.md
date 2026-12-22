# Deliver exports

An [export](export-files.md) publishes a complete set of files in a local folder. `deliver_to` also sends each published set to the places your clients or partners read from: an S3-compatible bucket, an SFTP server, a Postgres or ClickHouse database, or a mounted folder. Each place is a named destination in `phlo.yaml`, so the same export code delivers to each client's own bucket or warehouse, with different credentials in each environment.

Delivery is off until an export names a destination.

## Before you start

- A project with an `@phlo.export` asset. See [Export files](export-files.md).
- `phlo-core-plugins` for buckets, SFTP and folders; `phlo-postgres` or `phlo-clickhouse` for tables. `phlo[defaults]` and `phlo[ducklake]` include `phlo-core-plugins` and `phlo-postgres`.
- The credentials each destination needs, which go in the project's secrets.

## 1. Keep credentials in secrets

```bash
uv run phlo secrets set ACME_S3_SECRET_KEY
uv run phlo secrets set GLOBEX_SFTP_PASSWORD
uv run phlo secrets set INITECH_PG_PASSWORD
```

A `${NAME}` anywhere in a destination's settings is read from these secrets, so `phlo.yaml` holds no credential.

## 2. Name the destinations

Add them under `exports.destinations` in `phlo.yaml`. `to` is the destination's URL; the other keys are its settings.

```yaml
exports:
  destinations:
    acme_bucket:
      to: s3://acme-drop/phlo
      region: eu-west-2
      access_key: AKIAEXAMPLE
      secret_key: ${ACME_S3_SECRET_KEY}
    globex_sftp:
      to: sftp://phlo@sftp.globex.example/incoming
      password: ${GLOBEX_SFTP_PASSWORD}
      host_key: ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...
      layout: latest
    initech_warehouse:
      to: postgresql://loader@db.initech.example:5432/warehouse?sslmode=require
      password: ${INITECH_PG_PASSWORD}
      schema: phlo
```

## 3. Deliver from the export

Name the destinations in the export:

```python
@phlo.export(
    name="event_report",
    destination=".phlo/exports",
    outputs={"events": "events.csv", "summary": "summary.json"},
    deliver_to=["acme_bucket", "globex_sftp", "initech_warehouse"],
)
def event_report(context: ExportContext) -> None: ...
```

Run it as before. Once the set is published locally, phlo delivers it to each destination and records one result per destination in the materialisation's `phlo/export_deliveries` metadata.

Destinations are checked before the writer runs: an unknown name, a missing secret, a URL no installed destination recognises or a wrong setting fails the run without doing any work. Every destination is tried; if one refuses the set, the run fails after the others are done, and the local set stays published so a retry or `phlo exports deliver` can send it again.

## 4. Check and resend from the command line

```bash
uv run phlo exports destinations                 # every destination and its settings, no connection
uv run phlo exports test globex_sftp             # connect and confirm; writes nothing
uv run phlo exports deliver event_report   # send the current set again
uv run phlo exports deliver event_report --to acme_bucket
```

`test` and `deliver` run inside the orchestrator's container, where exports run and destinations are reachable; add `--local` to run them on this machine. Delivering a run a destination already has changes nothing there.

## Destinations

### Folders and buckets

`file:///path`, `s3://bucket/prefix` and `sftp://user@host/path` receive files. With the default `layout: runs` the set lands like the local export: `<export>/runs/<run>/` holds the files and `manifest.json`, and `<export>/current.json` names the newest manifest, which is written last. `layout: latest` replaces `<export>/` on every run, with `manifest.json` written last, for receivers that only want the newest files. Each file is written whole (a temporary name renamed into place on SFTP and folders), so a receiver never sees half a file. Artifact `uri`s in a delivered manifest are paths inside the run folder.

| URL | Settings |
| --- | --- |
| `file:///srv/outbox` | None. A folder that already exists, such as a mounted client share. The path is the one in the container that runs the export: your project folder is `/app` there, so `file:///app/outbox` is `outbox/` in the project. |
| `s3://bucket/prefix` | `endpoint` (`https://host[:port]`, or `http://` for a plain-HTTP server; default AWS), `region`, `access_key` and `secret_key` (optional `session_token`) or `credentials: environment` for the standard AWS environment variables, config files or instance role, and `encryption: sse-s3` or `sse-kms` with `kms_key_id`. Works with AWS S3, MinIO, RustFS and other S3-compatible stores. |
| `sftp://user@host[:port]/path` | `password` and/or `private_key` (the key's text) with optional `private_key_passphrase`; `host_key`, the server's public key as `ssh-keyscan -t ed25519 <host>` prints it. The host key is required unless you set `verify_host_key: false`. `/~/path` is relative to the login folder. The SSH agent and `~/.ssh` keys are never used. |

### Tables

`postgresql://` and `clickhouse://` load each CSV or Parquet output into a table; other outputs are skipped and listed in the result. A table is named `<export>_<output>` unless `tables` renames it:

```yaml
    initech_warehouse:
      to: postgresql://loader@db.initech.example/warehouse
      password: ${INITECH_PG_PASSWORD}
      schema: phlo
      tables:
        events: event_list                # or event_report.events: reporting.event_list
      mode: replace
```

A bare `<output>` key must name an output of every export delivered there; when one destination serves several exports, name the others' outputs as `<export>.<output>`. A key that matches nothing fails the delivery rather than loading into the default table.

| URL | Settings |
| --- | --- |
| `postgresql://user@host[:port]/database` | `password`, `schema` (default `public`, created when missing), `tables`, `mode`. libpq query keys such as `?sslmode=require` pass through. One transaction loads every table, so readers see all of a run or none of it. |
| `clickhouse://user@host:8123/database` (`clickhouses://` for HTTPS) | `password`, `tables`, `mode`. Each table is swapped with `EXCHANGE TABLES`, one at a time. |

`mode: replace` (the default) replaces a table's rows with the run's; when the columns are unchanged Postgres keeps the table, so its grants and the views on it survive. `mode: append` adds the run's rows. Column types come from the file: Parquet types map directly, CSV types are inferred, and lists, structs and maps are stored as JSON text. Each delivered run is recorded in `phlo_export_deliveries` in the destination's schema or database, which is how a repeated delivery is recognised.

## Add a destination

Destinations are plugins. A resource provider returns `ExportDestinationSpec`s from `get_export_destinations()`; each provider implements `phlo.capabilities.export_destinations.ExportDestination`:

- `match(url)` scores how specifically it recognises a URL (0 for not at all); the highest score wins and a tie is a configuration error;
- `check(target)` rejects a wrong URL or setting before anything runs;
- `probe(target)` connects without writing, for `phlo exports test`;
- `deliver(target, delivery)` delivers one complete set and returns a `DeliveryReceipt`.

File destinations can reuse `deliver_file_set`, which writes the set in commit order through an object with `put_file`, `put_bytes` and `get_bytes`. Table destinations can reuse `table_loads`, `check_table_options` and `read_arrow`. Error messages must never repeat a URL or setting value, which may hold a credential.
