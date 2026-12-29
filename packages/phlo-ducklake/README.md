# phlo-ducklake

DuckLake table store and catalogue for phlo: tables as Parquet on local disk or in an S3-compatible bucket, with snapshots and time travel, and no storage services.

## Installation

```bash
uv add phlo-ducklake
```

Select it in `phlo.yaml` (or create the project with `phlo init --stack puddle` or `--stack pond`):

```yaml
capabilities:
  defaults:
    table_store: ducklake
    catalog: ducklake
    query_engine: duckdb   # from phlo-duckdb
```

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `DUCKLAKE_CATALOG` | `.phlo/ducklake/catalog.sqlite` | Catalogue as `<backend>:<location>`: `sqlite:<path>`, `postgres:<dsn>`, `mysql:<dsn>`, `duckdb:<path>` (one process at a time) or `motherduck:<database>` |
| `DUCKLAKE_DATA_PATH` | `.phlo/ducklake/data/` | Where Parquet files are written: a directory, or `s3://bucket/prefix/` |
| `DUCKLAKE_S3_ACCESS_KEY_ID` / `DUCKLAKE_S3_SECRET_ACCESS_KEY` | the enabled in-stack store's keys, or the `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` secrets | Keys for an `s3://` data path; set both or neither |
| `DUCKLAKE_S3_ENDPOINT` | AWS | S3-compatible endpoint, for example `https://ACCOUNT_ID.r2.cloudflarestorage.com` |
| `DUCKLAKE_S3_REGION` / `DUCKLAKE_S3_URL_STYLE` | | Bucket region (`auto` for R2); `path` or `vhost` |
| `DUCKLAKE_S3_CREDENTIAL_CHAIN` | `false` | Use the machine's AWS credential chain instead of keys |
| `DUCKLAKE_METADATA_SCHEMA` | `ducklake` with `DUCKLAKE_CATALOG=postgres`, otherwise the backend's default (`public` on Postgres) | Catalogue schema for DuckLake's own `ducklake_*` tables, for example `ducklake` to keep them off a hosted Postgres's REST API. Not for a `sqlite` catalogue |
| `DUCKLAKE_CATALOG_NAME` | `lake` | Name the lakehouse is attached under |
| `DUCKLAKE_DEFAULT_NAMESPACE` | `raw` | Schema for unqualified table names |
| `DUCKLAKE_EXTENSION_DIRECTORY` | `.phlo/duckdb/extensions` | Where DuckDB keeps the `ducklake` extension |

`phlo storage use r2`, `s3` or `here` tries a place, moves the files of an existing lake there and writes these settings.

With an `s3://` data path, every connection registers the keys as a temporary DuckDB secret scoped to that path; nothing is written to disk, and a bucket path without keys is refused. A project with an S3 `object_store` block in `phlo.yaml` keeps the data under its `ducklake/` folder by default, and so does one that enables an in-stack store (`services.enabled: [seaweedfs]`, `[rustfs]` or `[minio]`), whose address and keys are used as they are.

SQLite is the default catalogue because a DuckDB-file catalogue lets only one process write at a time, which blocks Dagster run workers, the API and the CLI from sharing the lakehouse.

## Capabilities

- `table_store`: append, merge (delete + insert in one snapshot), overwrite, row deletes, schema policies, partitioning (identity, year, month, day, hour), retention, compaction, snapshot expiry, rollback, and Observatory table history (`TableRevisionStore`).
- `schema_migrator`: `phlo migrate schema` adds, drops, renames and widens columns, and changes which may be null, all in one snapshot.
- `catalog` and `catalog_scanner`: snapshots, namespaces and tables. No refs or promotion: DuckLake has no branches, so write-audit-publish stays off.

See the guide [Run a puddle or a pond](../../docs/guides/run-a-puddle-or-pond.md).
