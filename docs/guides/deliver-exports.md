# Deliver exports

An [export](export-files.md) writes a set of files into your project. This guide also sends those files to a client or partner: to an S3 bucket, an SFTP server, a Postgres or ClickHouse database, or a shared folder. You describe each place once in `phlo.yaml`, then name it in the export. To send to Snowflake, BigQuery or Databricks, see [Connect a warehouse](connect-warehouses.md#5-send-exports-to-a-warehouse).

## Before you start

- A project with an `@phlo.export` asset. See [Export files](export-files.md).
- The address of each destination, and the password or key it needs.
- For ClickHouse only, the package `phlo-clickhouse`: `uv add phlo-clickhouse`.

## 1. Store the passwords and keys

Each command asks for the value without showing it. The names are yours to choose:

```bash
uv run phlo secrets set ACME_S3_SECRET_KEY
uv run phlo secrets set GLOBEX_SFTP_PASSWORD
uv run phlo secrets set INITECH_PG_PASSWORD
```

You refer to a secret as `${NAME}` in `phlo.yaml`, so the file never contains the value itself.

## 2. Describe the destinations

Add them under `exports.destinations` in `phlo.yaml`. You choose the names. `to` is the address:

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

## 3. Name them in the export


```python
@phlo.export(
    name="event_report",
    destination=".phlo/exports",
    outputs={"events": "events.csv", "summary": "summary.json"},
    deliver_to=["acme_bucket", "globex_sftp", "initech_warehouse"],
)
def event_report(context: ExportContext) -> None: ...
```

Run the export as before. Phlo writes the files into your project first, then sends them to each destination.

If a name, setting or secret is wrong, the run stops before it writes anything. If one destination refuses the files, the others still get them, and the run then fails so that you notice. Send the files again with the command in step 4.

## 4. Check and resend from the command line

```bash
uv run phlo exports destinations           # list them and check the settings
uv run phlo exports test globex_sftp       # connect, without sending anything
uv run phlo exports deliver event_report   # send the newest files again
uv run phlo exports deliver event_report --to acme_bucket
```

`test` and `deliver` connect from the container that runs your exports. To connect from your own machine instead, add `--local`. Sending the same files twice changes nothing at the destination.

## Destinations

### Folders and buckets

`file:///path`, `s3://bucket/prefix` and `sftp://user@host/path` receive files. Choose how they are arranged with `layout`:

- `runs` (the default) keeps every run in its own folder, `<export>/runs/<run>/`. `<export>/current.json` names the newest one.
- `latest` keeps only the newest files, in `<export>/`.

Receivers never see half a file. `current.json`, or `manifest.json` with `latest`, is written last, so wait for it before you read the rest.

| URL | Settings |
| --- | --- |
| `file:///srv/outbox` | None. A folder that already exists, such as a mounted client share. The path is the one in the container that runs the export: your project folder is `/app` there, so `file:///app/outbox` is `outbox/` in the project. |
| `s3://bucket/prefix` | `endpoint` (`https://host[:port]`, or `http://` for a plain-HTTP server; default AWS), `region`, `access_key` and `secret_key` (optional `session_token`) or `credentials: environment` for the standard AWS environment variables, config files or instance role, and `encryption: sse-s3` or `sse-kms` with `kms_key_id`. Works with AWS S3, MinIO, RustFS and other S3-compatible stores. |
| `sftp://user@host[:port]/path` | `password` and/or `private_key` (the key's text) with optional `private_key_passphrase`; `host_key`, the server's public key as `ssh-keyscan -t ed25519 <host>` prints it. The host key is required unless you set `verify_host_key: false`. `/~/path` is relative to the login folder. The SSH agent and `~/.ssh` keys are never used. |

### Tables

`postgresql://` and `clickhouse://` load each CSV or Parquet file into a table. Other files are skipped. A table is named `<export>_<output>` unless `tables` renames it:

```yaml
    initech_warehouse:
      to: postgresql://loader@db.initech.example/warehouse
      password: ${INITECH_PG_PASSWORD}
      schema: phlo
      tables:
        events: event_list                # or event_report.events: reporting.event_list
      mode: replace
```

If several exports use the same destination, write `<export>.<output>` so that each name is clear.

| URL | Settings |
| --- | --- |
| `postgresql://user@host[:port]/database` | `password`, `schema` (default `public`, created when missing), `tables`, `mode`. libpq query keys such as `?sslmode=require` pass through. One transaction loads every table, so readers see all of a run or none of it. |
| `clickhouse://user@host:8123/database` (`clickhouses://` for HTTPS) | `password`, `tables`, `mode`. Each table is swapped with `EXCHANGE TABLES`, one at a time. |

`mode: replace` (the default) replaces the rows in the table. `mode: append` adds to them. Column types come from Parquet files as they are, and are guessed for CSV files. Lists and nested values are stored as JSON text.

Phlo adds a small table called `phlo_export_deliveries` next to yours. It uses that to notice when a run has been sent before.

## Add a destination

This is for plugin authors. A resource provider returns `ExportDestinationSpec`s from `get_export_destinations()`; each provider implements `phlo.capabilities.export_destinations.ExportDestination`:

- `match(url)` scores how specifically it recognises a URL (0 for not at all); the highest score wins and a tie is a configuration error;
- `check(target)` rejects a wrong URL or setting before anything runs;
- `probe(target)` connects without writing, for `phlo exports test`;
- `deliver(target, delivery)` delivers one complete set and returns a `DeliveryReceipt`.

File destinations can reuse `deliver_file_set`, which writes the set in commit order through an object with `put_file`, `put_bytes` and `get_bytes`. Table destinations can reuse `table_loads`, `check_table_options` and `read_arrow`. Error messages must never repeat a URL or setting value, which may hold a credential.
