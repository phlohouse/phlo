# Adopt a dbt project

This guide moves an existing dbt project, written for Snowflake, BigQuery, Databricks, Postgres or another warehouse, into a Phlo lakehouse with `phlo dbt adopt`, and checks that its SQL runs on the lakehouse's query engine with `phlo dbt portability`.

## Before you start

- You have a project created with `phlo init` (any stack) and its stack starts with `phlo services start`.
- You have a local copy of the dbt project. `phlo dbt adopt` never changes it.
- The raw tables the dbt sources read can be loaded into the lakehouse, for example with a dlt, Sling or Fivetran ingestion asset.

## 1. Preview the adoption

Run a dry run from the Phlo project folder:

```bash
uv run phlo dbt adopt ../analytics-dbt --source-schema raw --dry-run
```

Phlo reads which warehouse the project was written for from the adapter `type` in its own dbt profile (`profiles.yml` next to the project, in `DBT_PROFILES_DIR` or in `~/.dbt`). Only the adapter type and schema are read; no credential is copied. Pass `--from snowflake` (or `bigquery`, `databricks`, `postgres` ...) when no profile is available. The target is the engine Phlo runs dbt on, so a puddle or a pond (`--stack puddle`, `--stack pond`) ports to DuckDB and the default, a lake, ports to Trino. `--to` overrides it.

## 2. Adopt the project

```bash
uv run phlo dbt adopt ../analytics-dbt --source-schema raw
```

The command copies the project into `workflows/transforms/dbt` (`--into` picks another folder) and then:

| Step | What changes |
| --- | --- |
| Copy | Leaves out `target/`, `dbt_packages/`, `logs/`, `profiles.yml`, `.user.yml` and `.env`. |
| Sources | Removes each source's warehouse `database`, so it reads the lakehouse catalogue (and a run's branch in write-audit-publish runs). `--source-schema raw` points every source at the `raw` schema, where ingestion assets write by default. |
| Models, seeds, snapshots | Removes `+database`, `database` and `target_database` settings from `dbt_project.yml`, properties files and `config()` calls. |
| Schemas | When a model or seed (by name or alias) would build into a schema that holds a source table of the same name, counting any schema it already sets in `dbt_project.yml`, its properties or its own `config()`, that model gets `config(schema=...)` and that seed a properties entry. The custom schema is the warehouse profile's schema, or `analytics`; with dbt's default naming it is appended to the build schema (`raw` plus `marts` builds in `raw_marts`), and it never lands in a schema that holds sources. A project that overrides `generate_schema_name` is taken to use custom schemas as written. No other model moves. |
| SQL | Checks every model, snapshot, data test and analysis against the target dialect and rewrites the ones it can rewrite safely (casts, `IFF`, `NVL`, `DATEADD`, `QUALIFY`, `GROUP BY ALL`, date casts of timestamp text). `{{ ref() }}`, `{{ source() }}`, `{{ var() }}` and `config()` calls are kept as written. |
| Incremental models | A model with `unique_key` and no `incremental_strategy` gets the strategy the old warehouse used (`merge` on Snowflake), because adapters differ in their default. |

The report lists what it could not do:

- **Port by hand**: statements the target cannot run, with the target's form where there is one. Files with `{% if %}` or `{% for %}` blocks are checked but never rewritten, because a block's place in the SQL does not survive a rewrite. `SELECT * EXCLUDE` needs the columns listed on Trino. Warehouse-only hooks such as `alter session` have no equivalent.
- **Notes**: warehouse-only settings the target ignores (`snowflake_warehouse`, `cluster_by`, `transient`, BigQuery `partition_by`), and a `require-dbt-version` that excludes the dbt version Phlo runs.
- **Source tables**: every table the project reads. Load each into the lakehouse and link it with `meta.phlo_asset_key` so the model depends on its ingestion asset:

```yaml
sources:
  - name: shop
    schema: raw
    tables:
      - name: orders
        meta:
          phlo_asset_key: dlt_orders
```

## 3. Check the SQL

`phlo dbt portability` checks the project's SQL against the lakehouse's engine and exits non-zero while anything would not run unchanged:

```bash
uv run phlo dbt portability
```

After `phlo dbt compile`, `--compiled` checks the SQL dbt produced, with every macro expanded for the target adapter:

```bash
uv run phlo dbt compile
uv run phlo dbt portability --compiled
```

`--from` and `--to` check against other engines, and `--to` can be repeated. A project on the local DuckDB stack that may later move to Trino checks both:

```bash
uv run phlo dbt portability --from duckdb --to duckdb --to trino
```

The check is static. It reads each statement the way the source dialect does and the way the target does, and reports a statement when the readings differ or the target cannot read it. It cannot see column types, so a function that exists on both engines but behaves differently for one type is only found when the model runs.

## 4. Build it

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize --select '*'
```

dbt models, seeds and snapshots become Dagster assets and dbt tests become asset checks, as in [Transform with dbt](transform-with-dbt.md). Phlo refuses to load a dbt project whose model would write over a table one of its sources reads, naming the model and the table, instead of replacing the ingested rows.

## Related

- [Transform with dbt](transform-with-dbt.md) for how dbt runs in Phlo.
- [Ingest data](ingest-data.md) and [Sync Fivetran connections](sync-fivetran-connections.md) for loading the source tables.
- [Run a puddle or a pond](run-a-puddle-or-pond.md) for the DuckDB stacks.
