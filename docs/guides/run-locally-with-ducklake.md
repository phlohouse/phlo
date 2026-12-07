# Run locally with DuckLake and DuckDB

This guide starts a project whose tables live as Parquet files on local disk (DuckLake) and are queried in-process (DuckDB). The only services are Dagster and its PostgreSQL, plus the API and Observatory if you want them. No MinIO, Nessie or Trino.

Use it for one machine or a small team. Move to the lakehouse stack (Iceberg, Nessie, Trino) when you need branch-isolated writes, several engines on the same tables, or object storage.

## 1. Create the project

```bash
phlo init my-project --stack ducklake --template csv-batch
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

An existing project switches with `uv add "phlo[ducklake]"` and the same capability defaults. With only DuckLake and DuckDB installed, no defaults are needed: a single installed provider is selected on its own.

## 2. Start the services

```bash
phlo services init
phlo services start
```

Only PostgreSQL, Dagster, the API and Observatory are rendered. The API image gets the `ducklake` and `duckdb` extras instead of Iceberg, Nessie and Trino.

## 3. Ingest and transform

```bash
phlo materialize dlt_events --partition 2025-01-15
```

Add dbt models under `workflows/transforms/dbt/models` as usual (sources name the schema, for example `raw`) and materialize them the same way. dbt runs on DuckDB with the lake attached; phlo writes the dbt profile from the engine, so `profiles.yml` needs no edits.

## 4. Query

```bash
phlo duckdb tables
phlo duckdb query "select * from raw.events limit 10"
```

Observatory shows row counts, schemas, snapshots and previews for DuckLake tables, and notebook SQL cells run on DuckDB, read only, with no file access.

## Where things live

| Path | Contents |
| --- | --- |
| `.phlo/ducklake/catalog.sqlite` | The catalogue: tables, columns and snapshots |
| `.phlo/ducklake/data/` | Parquet data files |
| `.phlo/duckdb/extensions/` | DuckDB extensions, downloaded on first use |

Back these up together. For a lake shared by several machines, set `DUCKLAKE_CATALOG=postgres:dbname=... host=...` and `DUCKLAKE_DATA_PATH` to shared storage.

## Limits

- No branches: writes go to `main` and Write-Audit-Publish is off.
- One snapshot history for the whole lake: `vacuum` and `expire_history` apply to every table.
- The Query page and catalog browser need Trino; use notebooks or `phlo duckdb query`.

## Move to the lakehouse stack later

Ingestion assets write through the table store, so they move by changing the capability defaults and re-materialising. Check your dbt models first:

```bash
phlo duckdb portability workflows/transforms/dbt/models
```

It reports statements that would not run unchanged on Trino, such as `::` casts, `SELECT * EXCLUDE`, `GROUP BY ALL` and DuckDB-only functions, with the Trino form where there is one. Then install the lakehouse providers, set `table_store: iceberg`, `catalog: nessie`, `query_engine: trino`, run `phlo services init --force`, and re-materialise.
