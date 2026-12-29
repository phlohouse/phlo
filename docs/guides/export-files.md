# Export and send files

An *export* writes a set of files, such as a CSV and a summary, and publishes them together. A reader gets the whole new set or the whole old one, never a mix, even if the run fails halfway.

It can also send those files to somebody else: to an S3 bucket, an SFTP server, a Postgres or ClickHouse database, or a shared folder.

To export one table as it is, you need four lines in `phlo.yaml`. [Export a table](#export-a-table) shows them. For several files, a summary or a query of your own, [write the export in Python](#1-write-the-export): steps 1 to 3 write the files into your project, and steps 4 to 7 send them.

## Before you start

You need a project with its services running, and a table to export. The example uses `raw.events`. To send files, you also need the address of each destination and the password or key it needs. For ClickHouse, add its package: `uv add phlo-clickhouse`.

## Export a table

Name the export and its table under `exports.tables` in `phlo.yaml`:

```yaml
exports:
  tables:
    events_file: raw.events
```

Run it like any other asset:

```bash
uv run phlo run events_file
```

The file is `.phlo/exports/events_file/runs/<run>/events.csv`. The table's [access policy](../reference/access-policies.md) applies, so masked columns stay masked. The export runs after whatever writes the table, at the project's [schedule](../reference/configuration.md#schedules).

To send it somewhere, or to choose the columns, use the longer form. This copies the table to a Postgres database:

```yaml
exports:
  destinations:
    sales_db:
      to: postgresql://loader@db.example.com/sales
      password: ${SALES_DB_PASSWORD}
  tables:
    events:
      table: raw.events
      columns: [id, name, value]
      to: sales_db
```

| Setting | What it does |
| --- | --- |
| `table` | The table, as `schema.table`. |
| `columns` | The columns to export, in this order. Default: all of them. |
| `to` | One destination, or a list. `postgres` is the project's own PostgreSQL, which [REST and GraphQL](expose-data.md#publish-tables-to-postgres) read. It needs no entry under `destinations`. Default: the files stay in the project. |
| `file` | The file name. It ends in `.csv` or `.parquet`. Default: the table's name. |
| `cron` | A schedule for this export alone, or `never`. |

A database gets a table named like the export, here `events`. If the file goes only to databases, Phlo writes Parquet, so that the columns keep their types. [Store the passwords](#4-store-the-passwords-of-the-destinations) and [Describe the destinations](#5-describe-the-destinations) work the same for these exports.

## 1. Write the export

Save this as `domains/csv/exports/events.py`:

```python
import csv
import json

import phlo
from phlo.exports import ExportContext


@phlo.export(
    name="event_report",
    destination=".phlo/exports",
    outputs={"events": "events.csv", "summary": "summary.json"},
    reads=["raw.events"],
    resources=["trino"],
)
def event_report(context: ExportContext) -> None:
    query = context.select("raw.events", ["id", "name", "value"])
    rows = context.runtime.resources["trino"].execute(query)

    with (context.staging_dir / "events.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["id", "name", "value"])
        writer.writerows(rows)

    summary = {"rows": len(rows)}
    (context.staging_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
```

- `outputs` names every file the export promises. If one is missing when the function returns, the run fails and nothing is published.
- `context.staging_dir` is where you write them. Create folders inside it for nested paths, and close each file.
- `reads` names the tables that the function reads. The export runs after whatever writes them.
- `cron`, which is not used here, runs the export on a schedule of its own, such as `cron="0 6 * * *"`. If the project has a [schedule](../reference/configuration.md#schedules), the export already follows it and runs right after the table it reads.
- `resources` names what the function uses. `trino` runs a query and returns a list of rows. On a puddle or a pond, write `duckdb` in both places.

### Why use `context.select`

The files leave your stack, so nobody can check later who reads them. `context.select(table, columns)` writes the query with the table's [access policy](../reference/access-policies.md) applied: masked columns stay masked and filtered rows are left out. Without a policy it is a plain `SELECT`. A query you write yourself reads the raw table.

## 2. Run it

```bash
uv run phlo run event_report
```

```text
.phlo/exports/event_report/
├── current.json
└── runs/
    └── 0d3225.../
        ├── events.csv
        ├── summary.json
        └── manifest.json
```

Each run gets its own folder, which is never changed afterwards. `current.json` names the newest complete run. It is replaced last, in one step. Old runs are kept until you delete them.

## 3. Read the current set

```python
from pathlib import Path

from phlo.exports import resolve_export_manifest

manifest = resolve_export_manifest(".phlo/exports", "event_report")
for artifact in manifest.artifacts:
    print(artifact.metadata["name"], artifact.size_bytes, artifact.checksum)
    text = Path(artifact.uri).read_text(encoding="utf-8")
```

Call `resolve_export_manifest` once and read every file from the result. If you look up the current run again for each file, another run can publish in between and you read two halves of different sets.

`artifact.uri` is the path of the file where the export ran. On a puddle, that is a path on your machine. On a pond or a lake, it is a path inside the container, under `/app`. From your own machine, read `manifest.json` in the run's folder instead, or [send the files](#4-store-the-passwords-of-the-destinations) to where they are needed.

## 4. Store the passwords of the destinations

Each command asks for the value without showing it. The names are yours to choose:

```bash
uv run phlo secrets set ACME_S3_SECRET_KEY
uv run phlo secrets set GLOBEX_SFTP_PASSWORD
uv run phlo secrets set INITECH_PG_PASSWORD
```

You refer to a secret as `${NAME}` in `phlo.yaml`, so the file never contains the value itself.

## 5. Describe the destinations

Add them under `exports.destinations` in `phlo.yaml`. You choose the names. `to` is the address. To send to Snowflake, BigQuery or Databricks, see [Connect a warehouse](connect-warehouses.md#5-send-exports-to-a-warehouse).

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

## 6. Name them in the export

Add one line, `deliver_to`, to the export from step 1:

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

If a name, setting or secret is wrong, the run stops before it writes anything. If one destination refuses the files, the others still get them, and the run then fails so that you notice. Send the files again with the command in step 7.

## 7. Check and resend from the command line

```bash
uv run phlo exports destinations
uv run phlo exports test globex_sftp
uv run phlo exports deliver event_report
uv run phlo exports deliver event_report --to acme_bucket
```

`destinations` lists them and checks the settings. `test` connects without sending anything. `deliver` sends the newest files again, to all of them or to one.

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

`postgresql://` and `clickhouse://` load each CSV or Parquet file into a table. Other files are skipped. A table is named `<export>_<output>`, or only `<export>` if the output has the same name. `tables` renames it:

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
| `postgresql://user@host[:port]/database` | `password`, `schema` (default `public`, created when missing), `ledger_schema`, `tables`, `mode`. libpq query keys such as `?sslmode=require` pass through. One transaction loads every table, so readers see all of a run or none of it. |
| `clickhouse://user@host:8123/database` (`clickhouses://` for HTTPS) | `password`, `tables`, `mode`. Each table is swapped with `EXCHANGE TABLES`, one at a time. |

`mode: replace` (the default) replaces the rows in the table. `mode: append` adds to them. Column types come from Parquet files as they are, and are guessed for CSV files. A CSV column stays text when a number would lose digits, such as the postcode `01069`. Lists and nested values are stored as JSON text, and intervals as ISO 8601 text such as `P1M2DT3.5S`.

Phlo adds a small table called `phlo_export_deliveries` next to yours. It uses that to notice when a run has been sent before. In Postgres, you can use `ledger_schema` to put it in another schema.

## If a run fails

The last complete set stays current. Fix the function and run it again. Until the first run succeeds, `resolve_export_manifest` raises `FileNotFoundError`.

| You see | Do this |
| --- | --- |
| `Missing export output: events.csv` | The function returned without writing a file named in `outputs`. |
| `KeyError: 'trino'` | Add the name to `resources=[...]` in the decorator. On a puddle or a pond, use `duckdb` instead. |
| `Export run ... already has different content` | A retry of the same run wrote other data than the first attempt. Start a new run. |

## Add a destination

This is for plugin authors. A resource provider returns `ExportDestinationSpec`s from `get_export_destinations()`; each provider implements `phlo.capabilities.export_destinations.ExportDestination`:

- `match(url)` scores how specifically it recognises a URL (0 for not at all); the highest score wins and a tie is a configuration error;
- `check(target)` rejects a wrong URL or setting before anything runs;
- `probe(target)` connects without writing, for `phlo exports test`;
- `deliver(target, delivery)` delivers one complete set and returns a `DeliveryReceipt`.

A publish target that also has `export_target(name)` can be named in `to` and `deliver_to` without an entry in `phlo.yaml`. `export_target(name)` returns the address and settings of the project's own database. The destination that recognises the address does the rest.

File destinations can reuse `deliver_file_set`, which writes the set in commit order through an object with `put_file`, `put_bytes` and `get_bytes`. Table destinations can reuse `table_loads`, `check_table_options` and `read_arrow`. Error messages must never repeat a URL or setting value, which may hold a credential.

## Related

- [Share it with others](../learn/share-it-with-others.md#3-send-finance-a-file-every-morning) builds an export for a finance team, with a schedule.
- [`phlo.export` reference](../reference/python-api.md#phloexport) for every argument, retries and storage guarantees.
