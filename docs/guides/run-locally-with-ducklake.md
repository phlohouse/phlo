# Run locally with DuckLake and DuckDB

This guide starts a project whose tables live as Parquet files on local disk (DuckLake) and are queried in-process (DuckDB). The only services are Dagster and its PostgreSQL, plus the API and Observatory if you want them. No MinIO, Nessie or Trino. To run without Docker at all, see [Run phlo without Docker on DBOS](run-phlo-on-dbos.md).

Use it for one machine or a small team. It is a supported stack: a nightly CI lane runs it from a fresh project through ingestion, dbt, quality checks and queries in the API and Observatory. Move to the lakehouse stack (Iceberg, Nessie, Trino) when you need branch-isolated writes or several engines on the same tables. The data can live on local disk or in an S3-compatible bucket.

## 1. Create the project

```bash
uvx --from "phlo[defaults]" phlo init my-project --stack ducklake --template csv-batch
cd my-project
uv sync
```

`--stack ducklake` makes the project depend on `phlo[ducklake]` and writes:

```yaml
capabilities:
  defaults:
    table_store: ducklake
    catalog: ducklake
    query_engine: duckdb
```

An existing project switches with `uv add "phlo[ducklake]"` and the same capability defaults in `phlo.yaml`.

## 2. Start the services

```bash
uv run phlo services init
uv run phlo services start
```

Only PostgreSQL, Dagster, the API and Observatory are rendered. The API image gets the `ducklake` and `duckdb` extras instead of Iceberg, Nessie and Trino.

## 3. Ingest and transform

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

Add dbt models under `workflows/transforms/dbt/models` as usual (sources name the schema, for example `raw`) and materialize them the same way. dbt runs on DuckDB with the lake attached; phlo writes the dbt profile from the engine, so `profiles.yml` needs no edits.

## 4. Query

```bash
uv run phlo duckdb tables
uv run phlo duckdb query "select * from raw.events limit 10"
```

Observatory shows row counts, schemas, snapshots and previews for DuckLake tables. The Query page and notebook SQL cells run on DuckDB, read only, with no file access: the Query page lists schemas, tables, views and columns, shows table definitions and comments, and explains plans.

## Where things live

| Path | Contents |
| --- | --- |
| `.phlo/ducklake/catalog.sqlite` | The catalogue: tables, columns and snapshots |
| `.phlo/ducklake/data/` | Parquet data files |
| `.phlo/duckdb/extensions/` | DuckDB extensions, downloaded on first use |

Back these up together. For a lake shared by several machines, set `DUCKLAKE_CATALOG=postgres:dbname=... host=...` and keep the data in a bucket (below).

DuckLake keeps its own `ducklake_*` tables in the catalogue database's default schema, which is `public` on Postgres. A hosted Postgres such as Supabase serves `public` over its REST API, so put them in their own schema with `DUCKLAKE_METADATA_SCHEMA`:

```yaml
env:
  DUCKLAKE_CATALOG: postgres:postgresql://USER@HOST:5432/postgres
  DUCKLAKE_METADATA_SCHEMA: ducklake
```

Set it before the first pull: a lake made in one schema is not found from another. A SQLite catalogue has no schemas, so Phlo refuses the setting there.

## Keep the data in an object store on this machine

Enable an object store service and the lake's data goes into it, under `s3://lake/ducklake/`. The address and the generated keys come from the store, so there is nothing else to set:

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

## Move to the lakehouse stack later

One command moves the project, so nothing has to be read from your sources again:

```bash
uv run phlo migrate stack lakehouse --check   # reports SQL that Trino reads differently
uv run phlo migrate stack lakehouse
```

It needs Docker and a project that uv installs, on Dagster or Airflow; it refuses a project on [DBOS](run-phlo-on-dbos.md). Stop `phlo dev` first. The command then:

1. saves which days are loaded, and stops the services;
2. installs the lakehouse packages, selects their providers in `phlo.yaml` and checks that they can do what your assets ask for;
3. copies every table, reads it back and compares row counts and, for each column, the empty values, the lowest, the highest and the total;
4. tells the new Dagster which days are loaded, without running anything, and creates your views;
5. removes the DuckLake packages and starts the new stack.

If a step fails, your files, packages and services are put back as they were. The DuckLake tables are only read, never changed.

### Before you move

`--check` lists statements that Trino would refuse or read differently, such as `::` casts, `SELECT * EXCLUDE` and DuckDB-only functions, with the Trino form where there is one. It covers your models and the masks and filters in `access_policies`. These stop the move; `--ignore-sql` moves anyway. SQL whose result depends on the types of your columns is listed to look at, and doesn't stop it.

`phlo duckdb portability workflows/transforms/dbt/models` also flags incremental models with a `unique_key` but no `incremental_strategy`: dbt-duckdb replaces matching rows there while dbt-trino appends them, so set `incremental_strategy='merge'`, which both run.

Iceberg has no `change_tracking`, and the move stops when an ingestion asset uses it. Remove it from the asset first. Soft-deleted rows then stay in the table as ordinary rows, and the `_current` view that hid them is not created.

### What moves

| Item | After the move |
| --- | --- |
| Files source state and dlt cursors | Kept: they live in `.phlo/state/`, so incremental sources continue where they stopped |
| Generated secrets, the PII hash key included | Kept, so hashed values still match |
| Tables | Current rows, column types, NOT NULL columns and partitioning |
| Views | Created again on Trino; one that fails is named, and the move goes on |
| Snapshot history and time travel | Stays in DuckLake |
| Loaded partitions and run evidence | Moved, each at the time it really loaded. Two Docker stacks of the same project share PostgreSQL and already have them |
| Runs in `phlo logs` | Kept: they are files in `.phlo/runs/` |
| Dagster's own list of runs and their logs | Stays with the old Dagster |

### Go back

```bash
uv run phlo migrate stack --undo
```

This returns to the DuckLake tables as you left them. It is refused once the new stack has loaded something, because those rows are not in DuckLake. Move back with them instead, which overwrites the old tables:

```bash
uv run phlo migrate stack ducklake --replace
```

If you used `phlo dev` before, its Dagster on your machine is told about the new loads too.

Once you are happy with the new stack, remove the `.phlo/ducklake` folder.

### Move by hand

Use these steps when uv does not install your project, or to copy only some tables.

1. Install the lakehouse providers next to DuckLake, so the old lake can still be read:

   ```bash
   uv add "phlo[defaults,ducklake]"
   ```

2. In `phlo.yaml`, select the lakehouse stack:

   ```yaml
   capabilities:
     defaults:
       table_store: iceberg
       catalog: nessie
       query_engine: trino
   ```

3. Save which days are loaded and the run evidence, while the old stack's record can still be read:

   ```bash
   uv run phlo migrate history save --local
   ```

   `--local` is for Dagster on this machine (`phlo dev`). Leave it out when Dagster already runs in the project's Docker stack.

4. Regenerate and start the services:

   ```bash
   uv run phlo services init --force
   uv run phlo services start
   ```

5. Copy the tables. Run it in the Dagster code container, which reaches MinIO and Nessie by their service names and sees the project's `.phlo/ducklake` folder:

   ```bash
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake --dry-run
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake
   ```

   Each table is exported, imported in one commit and its row count checked on both sides. A table that already has rows in Iceberg is refused unless you pass `--replace`; `--table raw.events` copies one table. A failed table is reported, the rest still run, and the command exits non-zero.

6. Give the saved history to the new stack, so that it shows those days as loaded:

   ```bash
   uv run phlo migrate history load
   ```

   Nothing runs. Each load keeps the time it really happened, so freshness checks don't take old data for new, and loading the history twice adds nothing.

7. Rebuild the views. They are not copied, and an incremental model that reads one fails until it exists, so materialise your view models first.

8. Materialise as usual. Ingestion merges into the copied tables, and dbt models carry on from the copied state.

Load the history before you backfill. Without it the new Dagster shows every day as missing. Loading a day again is harmless with `merge_strategy="merge"`, but with `"append"` it adds the rows a second time.

To go back by hand, copy while the lakehouse services still run, because the DuckLake stack does not include them:

```bash
uv run phlo services exec dagster-code -- phlo migrate tables --from iceberg --to ducklake --replace
```

`--replace` overwrites what an earlier move left in the lake. Save the history there too, with `phlo migrate history save`. Then select the DuckLake capabilities in `phlo.yaml`, uninstall the lakehouse packages (`phlo services init` renders the services of every installed package, whichever are selected) and run `phlo services init --force`. Finish with `phlo migrate history load`, with `--local` if you go back to `phlo dev`.
