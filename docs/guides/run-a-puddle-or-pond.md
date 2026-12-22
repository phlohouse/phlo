# Run a puddle or a pond

A puddle and a pond both keep tables in DuckLake (Parquet files plus a catalogue database) and query them in-process with DuckDB. They differ in where that data lives and in how many people can use it:

| | puddle | pond |
| --- | --- | --- |
| For | One person on one machine | A small team sharing one machine |
| Docker | Not needed | Needed |
| Catalogue | A SQLite file in the project | The stack's PostgreSQL |
| Table files | `.phlo/ducklake/data/` in the project | SeaweedFS, under `s3://lake/ducklake/` |
| Assets and schedules run | In the command you type, or in `phlo worker` | In the `dbos-worker` container |
| Observatory and API | No | Yes |

Both start with [DBOS](run-phlo-on-dbos.md) as the orchestrator and [phlo-transform](transform-with-phlo-transform.md) for SQL models. Choose others with `--orchestrator dagster` (or `airflow`) and `--transform dbt`. Nightly CI runs both stacks from a fresh project.

Choose a lake (Iceberg, Nessie, MinIO, Trino) when you need Write-Audit-Publish on branches, or several engines writing the same tables. You can start small: [one command moves a project](move-between-stacks.md) between the three.

## Start a puddle

```bash
uvx --from "phlo[defaults]" phlo init notes --stack puddle --template csv-batch
cd notes
uv sync
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo duckdb query "select * from raw.events limit 10"
```

Nothing has to be started. The first use of phlo-transform downloads its engine (about 100 MB) for your machine; no Rust is needed.

To run schedules, keep `uv run phlo worker` up.

With `--orchestrator dagster` the project does need Docker, for Dagster and its PostgreSQL: run `uv run phlo services init` and `uv run phlo services start` before you materialise. The tables stay on disk.

## Start a pond

```bash
uvx --from "phlo[defaults]" phlo init shop --stack pond --template csv-batch
cd shop
uv sync
uv run phlo services init
uv run phlo services start
uv run phlo materialize dlt_events --partition 2025-01-15
```

Five services start: PostgreSQL, SeaweedFS, the worker, the API and Observatory ([localhost:3001](http://localhost:3001)). `phlo.yaml` holds what makes the project a pond:

```yaml
env:
  DUCKLAKE_CATALOG: postgres   # the catalogue goes in the stack's own PostgreSQL
services:
  seaweedfs:
    enabled: true
  dbos-worker:
    enabled: true
```

`phlo materialize` hands over to the worker, and schedules run there. `phlo duckdb query` works on your machine and in the container alike. For other tools, `uv run phlo connect` prints how to open the lake with DuckDB.

Several people and processes can read and write at once: PostgreSQL keeps the catalogue consistent, and two runs never write one asset at the same time.

SeaweedFS is a preview package.

## Transform

Put SQL models in `transforms/`, for example `transforms/gold/by_name.sql`, and build them with `uv run phlo materialize "+by_name"`. See [Transform with phlo-transform](transform-with-phlo-transform.md).

With dbt, add models under `workflows/transforms/dbt/models` as usual (sources name the schema, for example `raw`). dbt runs on DuckDB with the lake attached; phlo writes the dbt profile from the engine, so `profiles.yml` needs no edits.

## Query

```bash
uv run phlo duckdb tables
uv run phlo duckdb query "select * from raw.events limit 10"
```

Where Observatory runs, it shows row counts, schemas, snapshots and previews for DuckLake tables. The Query page and notebook SQL cells run on DuckDB, read only, with no file access: the Query page lists schemas, tables, views and columns, shows table definitions and comments, and explains plans.

## Where things live

| Path | Contents |
| --- | --- |
| `.phlo/ducklake/catalog.sqlite` | A puddle's catalogue: tables, columns and snapshots |
| `.phlo/ducklake/data/` | A puddle's Parquet data files |
| The `ducklake` schema of the stack's PostgreSQL | A pond's catalogue |
| `s3://lake/ducklake/` in SeaweedFS | A pond's Parquet data files |
| `.phlo/duckdb/extensions/` | DuckDB extensions, downloaded on first use |

`phlo backup` covers a pond, catalogue and files together. For a puddle, copy `.phlo/ducklake/` while nothing writes. Very small writes stay in the catalogue until DuckLake flushes them to files.

## Use another catalogue database

For a lake shared by several machines, name a database of your own and keep the data in a bucket (below):

```yaml
env:
  DUCKLAKE_CATALOG: postgres:postgresql://USER@HOST:5432/postgres
  DUCKLAKE_METADATA_SCHEMA: ducklake
```

DuckLake keeps its own `ducklake_*` tables in that database's default schema, which is `public` on Postgres. A hosted Postgres such as Supabase serves `public` over its REST API, so put them in their own schema with `DUCKLAKE_METADATA_SCHEMA`. Set it before the first pull: a lake made in one schema is not found from another. A SQLite catalogue has no schemas, so Phlo refuses the setting there.

## Keep the data in an object store on this machine

A pond already does this. On a puddle, enable an object store service and the lake's data goes into it, under `s3://lake/ducklake/`. The address and the generated keys come from the store, so there is nothing else to set:

```bash
uv add phlo-seaweedfs
```

```yaml
# phlo.yaml
services:
  enabled: [seaweedfs]   # or rustfs, or minio
```

```bash
uv run phlo services init
uv run phlo services start
```

SeaweedFS (preview) also runs without Docker. Install its `weed` program, then start it as a process on this machine:

```bash
uv run phlo services start --native --service seaweedfs
```

A lake that already has tables on disk is refused after the switch, because its files are not in the store. Either keep them on disk (`DUCKLAKE_DATA_PATH: .phlo/ducklake/data` under `env:`), or copy the contents of `.phlo/ducklake/data/` to `s3://lake/ducklake/` with the same folders and remove the local copy.

## Keep the data in a bucket

The Parquet data can live in any S3-compatible bucket: AWS S3, Cloudflare R2, MinIO, RustFS or Tigris. The catalogue stays a database (SQLite by default, or Postgres for several machines). Every pull then adds snapshots to the same lake in the bucket.

Point the data path at the bucket and store the keys as project secrets. For Cloudflare R2:

```bash
uv run phlo secrets set DUCKLAKE_S3_ACCESS_KEY_ID
uv run phlo secrets set DUCKLAKE_S3_SECRET_ACCESS_KEY
```

```yaml
# phlo.yaml
env:
  DUCKLAKE_DATA_PATH: s3://my-bucket/lake/
  DUCKLAKE_S3_ENDPOINT: https://ACCOUNT_ID.r2.cloudflarestorage.com
  DUCKLAKE_S3_REGION: auto
```

Then run `phlo services init` so the stack's containers get the settings.

| Variable | Default | Description |
| --- | --- | --- |
| `DUCKLAKE_S3_ACCESS_KEY_ID` | the enabled store's, or the `S3_ACCESS_KEY_ID` secret | Access key |
| `DUCKLAKE_S3_SECRET_ACCESS_KEY` | the enabled store's, or the `S3_SECRET_ACCESS_KEY` secret | Secret key. Set both or neither |
| `DUCKLAKE_S3_ENDPOINT` | AWS | Endpoint of an S3-compatible service. `http://` turns TLS off |
| `DUCKLAKE_S3_REGION` | DuckDB's (`us-east-1`) | Bucket region; `auto` for R2 |
| `DUCKLAKE_S3_URL_STYLE` | `path` with an endpoint, else `vhost` | `path` or `vhost` addressing |
| `DUCKLAKE_S3_CREDENTIAL_CHAIN` | `false` | Use the machine's AWS credentials (environment, profile, instance role) instead of keys |

A project that already has an S3 `object_store` block in `phlo.yaml` (see [Keep tables in your bucket](keep-tables-in-your-bucket.md)) needs none of this: the lake's data goes under that location's `ducklake/` folder, with its endpoint, region and the `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` secrets.

Every DuckDB connection (Dagster writes and maintenance, dbt, the API, `phlo duckdb`) registers the keys as a temporary secret scoped to the data path, so they never reach disk and no other S3 read in the session uses them. A bucket data path without keys is refused with the names of the missing settings. `phlo connect` prints a DuckDB recipe that creates the same secret, with the key taken from `phlo secrets get`.

Snapshot expiry and file cleanup delete files in the bucket, so the keys need delete permission on the data path. Only `s3://` paths are supported.

## History and time travel

DuckLake keeps one snapshot history for the whole lake, and dbt commits a snapshot for every statement it runs. After a dbt build succeeds, Phlo expires the snapshots between the lake's state before the build and its state after it that only touched the schemas the build wrote, and deletes the files only those snapshots used. The two states stay readable. Snapshots that another writer (an ingestion run, say) committed during the build are kept. dbt's own commits carry no label, so when two dbt builds run at the same time, or a build fails, nothing is expired: Phlo records each build's start and end in a `phlo_build_runs` table next to DuckLake's tables in the catalogue database to tell. A DuckDB session of your own that writes to the build's schemas while it runs looks like the build, so keep such writes out of a build's window. Set `DBT_KEEP_BUILD_SNAPSHOTS=true` to keep every snapshot.

Each Phlo table write (create, append, merge, overwrite, delete, rollback, import and retention delete) is committed with the asset, partition and run it belongs to. `phlo` is the author, and `lake.snapshots()` shows them in `commit_extra_info`. A backfill commits today, but its partitions are older dates, so the lake's `snapshot_for_date` macro finds the snapshot for a logical date:

```sql
SET VARIABLE s = lake.main.snapshot_for_date('2026-01-31', 'raw.events');
SELECT * FROM lake.raw.events AT (VERSION => getvariable('s'));
```

It returns the newest snapshot that a Phlo write made for a partition on or before the date (for one table when you name it), which is the table as of that date when partitions were loaded in date order.

DuckLake supports the `change_tracking` ingestion argument: unchanged rows are not rewritten, a run with no changes adds no snapshot, keys a full refetch no longer has get `_phlo_deleted_at`, and `<namespace>_current.<table>` views hold the live rows. Changed rows are updated in place, so `lake.table_changes(...)` reports them as updates. See [Write only what changed](control-how-rows-are-written.md#write-only-what-changed).

## Limits

- No branches: writes go to `main` and Write-Audit-Publish is off.
- One snapshot history for the whole lake: `vacuum` and `expire_history` apply to every table.

## Move to another stack

See [Move between stacks](move-between-stacks.md).
