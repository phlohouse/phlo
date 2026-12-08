# phlo-duckdb

DuckDB as Phlo's query engine. Queries run in-process against the selected table store, which DuckDB attaches (DuckLake today).

## Installation

```bash
uv add "phlo-duckdb[dbt]"
```

Select it with `capabilities.defaults.query_engine: duckdb`. A table store that cannot be attached to DuckDB is refused with a message naming it.

## What it provides

- `query_engine`: `query`, `execute`, `preview` and pandera quality checks on the lake.
- `read_only_query`: notebook SQL cells and Observatory asset previews, one validated read-only statement with file access off and the configuration locked.
- `access_policy_enforcer`: `access_policies` column masks and row filters in `phlo.yaml` apply to everyone reading through notebooks, asset previews and Observatory table previews (DuckDB has no users). Pipelines and `phlo duckdb query` read the raw tables. See [Column masks and row filters](../../docs/reference/configuration.md#column-masks-and-row-filters-access_policies).
- dbt: the engine writes the dbt-duckdb output (lake attached, extensions, settings), so `profiles.yml` needs no edits.
- CLI: `phlo duckdb query "<sql>"`, `phlo duckdb tables`, and `phlo duckdb portability [paths]`, which reports SQL that would not run unchanged on Trino.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `DUCKDB_THREADS` | `0` (all cores) | Worker threads per query |
| `DUCKDB_MEMORY_LIMIT` | DuckDB's | Memory limit per connection, for example `4GB` |
| `DUCKDB_EXTENSION_DIRECTORY` | `.phlo/duckdb/extensions` | Where extensions are kept |
| `DUCKDB_DBT_THREADS` | `1` | dbt threads |

See the guide [Run locally with DuckLake and DuckDB](../../docs/guides/run-locally-with-ducklake.md).
