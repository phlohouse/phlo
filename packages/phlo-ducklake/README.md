# phlo-ducklake

DuckLake table store and catalogue for Phlo: tables as Parquet on local disk, with snapshots and time travel, and no storage services.

## Installation

```bash
uv add phlo-ducklake
```

Select it in `phlo.yaml` (or create the project with `phlo init --stack ducklake`):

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
| `DUCKLAKE_CATALOG` | `.phlo/ducklake/catalog.sqlite` | Catalogue as `<backend>:<location>`: `sqlite:<path>`, `postgres:<dsn>`, `mysql:<dsn>` or `duckdb:<path>` (one process at a time) |
| `DUCKLAKE_DATA_PATH` | `.phlo/ducklake/data/` | Where Parquet files are written |
| `DUCKLAKE_CATALOG_NAME` | `lake` | Name the lake is attached under |
| `DUCKLAKE_DEFAULT_NAMESPACE` | `raw` | Schema for unqualified table names |
| `DUCKLAKE_EXTENSION_DIRECTORY` | `.phlo/duckdb/extensions` | Where DuckDB keeps the `ducklake` extension |

SQLite is the default catalogue because a DuckDB-file catalogue lets only one process write at a time, which blocks Dagster run workers, the API and the CLI from sharing the lake.

## Capabilities

- `table_store`: append, merge (delete + insert in one snapshot), overwrite, row deletes, schema policies, partitioning (identity, year, month, day, hour), retention, compaction, snapshot expiry, rollback, and Observatory table history (`TableRevisionStore`).
- `catalog` and `catalog_scanner`: snapshots, namespaces and tables. No refs or promotion: DuckLake has no branches, so Write-Audit-Publish stays off.

See the guide [Run locally with DuckLake and DuckDB](../../docs/guides/run-locally-with-ducklake.md).
