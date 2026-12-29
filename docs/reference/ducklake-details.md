# DuckLake details

How phlo stores tables on a puddle or a pond. [Run a puddle or a pond](../guides/run-a-puddle-or-pond.md) has the steps to start one.

## Where things are kept

| Place | Contents |
| --- | --- |
| `.phlo/ducklake/catalog.sqlite` | A puddle's catalogue: its tables, columns and versions |
| `.phlo/ducklake/data/` | A puddle's Parquet files |
| The `ducklake` schema in the stack's PostgreSQL | A pond's catalogue |
| `s3://lake/ducklake/` in SeaweedFS | A pond's Parquet files |
| `.phlo/duckdb/extensions/` | DuckDB extensions, downloaded when first used |

Very small writes stay in the catalogue until DuckLake moves them to files, so a new table may have no Parquet file yet.

A pond is made by these lines in `phlo.yaml`:

```yaml
env:
  DUCKLAKE_CATALOG: postgres
services:
  seaweedfs:
    enabled: true
  dbos-worker:
    enabled: true
```

## Catalogue settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `DUCKLAKE_CATALOG` | a SQLite file in the project | `postgres` for the stack's own PostgreSQL, `postgres:postgresql://...` for another, or `motherduck:NAME` for a database in MotherDuck |
| `DUCKLAKE_METADATA_SCHEMA` | `ducklake` in the stack's own PostgreSQL, otherwise the database's default schema | The PostgreSQL schema that holds DuckLake's own tables |

Give the catalogue its own schema in a hosted database. Some, such as Supabase, publish everything in the `public` schema through a web API. A SQLite catalogue has no schemas, so phlo refuses the second setting there.

## Bucket settings

[`phlo storage use`](../guides/run-a-puddle-or-pond.md#keep-the-data-in-a-bucket) writes these settings and moves the files. Change the settings by hand only if the project has no tables yet. If you change them by hand, phlo looks for the files in the new place. It does not copy the files there. A bucket address must start with `s3://`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `DUCKLAKE_DATA_PATH` | see above | Where the Parquet files go |
| `DUCKLAKE_S3_ACCESS_KEY_ID` | the enabled store's, or the `S3_ACCESS_KEY_ID` secret | Access key |
| `DUCKLAKE_S3_SECRET_ACCESS_KEY` | the enabled store's, or the `S3_SECRET_ACCESS_KEY` secret | Secret key. Set both keys or neither |
| `DUCKLAKE_S3_ENDPOINT` | Amazon S3 | Address of another storage service. `http://` turns encryption off |
| `DUCKLAKE_S3_REGION` | the enabled store's, otherwise DuckDB's own (`us-east-1`) | The bucket's region. Use `auto` for R2 |
| `DUCKLAKE_S3_URL_STYLE` | `path` with an endpoint, otherwise `vhost` | Whether the bucket name is in the path or the host name |
| `DUCKLAKE_S3_CREDENTIAL_CHAIN` | `false` | Use the AWS sign-in of the machine (environment, profile or instance role) instead of keys |

If `phlo.yaml` already has an `object_store` block for S3 (see [Keep tables in your own bucket](../guides/keep-tables-in-your-bucket.md)), set none of these. The files go in the `ducklake/` folder of that location.

phlo gives the keys to DuckDB for each connection and never writes them to disk. DuckDB uses them only for the data path. If the keys are missing, phlo stops and names the settings.

## Keep a puddle's files in a storage service

A puddle can keep its files in SeaweedFS on the same machine, without Docker. Install SeaweedFS's `weed` program, then add the service. phlo finds the address and makes the keys by itself:

```bash
uv run phlo services add seaweedfs
```

RustFS and MinIO only run in Docker. To use one of them, or SeaweedFS in Docker, first let the project use Docker in `phlo.yaml`:

```yaml
infrastructure:
  container_backend: docker
```

Then add it:

```bash
uv run phlo services init
uv run phlo services add rustfs
```

If the puddle already has tables on disk, phlo stops with an error. This is because the files of these tables are not in the storage service. To keep the files on disk, set `DUCKLAKE_DATA_PATH: .phlo/ducklake/data` under `env:`. To move the files into the storage service, first add that same setting. Then start the storage service, and run:

```bash
uv run phlo storage use here
```

## Read a table as it was on a date

Every write makes a new version of the lakehouse, called a snapshot. phlo records on each one which asset, partition and run made it. `lake.snapshots()` lists them, with that record in the `commit_extra_info` column.

A backfill writes today, but for older dates. The `snapshot_for_date` macro finds the version that belongs to a date:

```sql
SET VARIABLE s = lake.main.snapshot_for_date('2026-01-31', 'raw.events');
SELECT * FROM lake.raw.events AT (VERSION => getvariable('s'));
```

It returns the newest version that phlo wrote for a partition on or before that date. That is the table as of the date if you loaded the partitions in date order. Leave out the table name to look at every table.

## Snapshots made by dbt

dbt makes a snapshot for every statement it runs. After a successful build, phlo removes the ones in between, and keeps the versions from before and after the build. It keeps every snapshot when a build fails, or when two builds ran at once, and it keeps snapshots made by other runs.

A DuckDB session of your own that writes to the same schemas during a build looks like part of the build. Avoid that, or set `DBT_KEEP_BUILD_SNAPSHOTS=true` to keep every snapshot.

phlo records when builds start and end in a `phlo_build_runs` table next to DuckLake's own tables.

## Write only what changed

DuckLake supports the `change_tracking` argument for loads:

- Rows that did not change are not written again, and a load with no changes makes no snapshot.
- Rows that are missing from a full load get a date in `_phlo_deleted_at`.
- The view `<schema>_current.<table>` shows only the rows that are not deleted.
- `lake.table_changes(...)` shows changed rows as updates.

See [Write only what changed](../guides/control-how-rows-are-written.md#write-only-what-changed).
