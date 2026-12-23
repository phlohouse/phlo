# Adopt a dbt project

If you have a dbt project that runs on Snowflake, BigQuery, Databricks, Postgres or another warehouse, you can move it into Phlo. `phlo dbt adopt` copies the project and changes the SQL that your lakehouse would not understand. It then lists what you have to change by hand.

## Before you start

- A Phlo project with its services running.
- A copy of the dbt project on your machine. Phlo reads it and never changes it.
- A way to load the tables that your models read. See [Write a load in Python](ingest-data.md) and [Sync Fivetran connections](sync-fivetran-connections.md).

## 1. See what would change

From your Phlo project's folder, give the path to the dbt project. With `--dry-run`, nothing is written:

```bash
uv run phlo dbt adopt ../analytics-dbt --source-schema raw --dry-run
```

`--source-schema raw` says that the tables your models read will be in the `raw` schema, which is where Phlo loads data by default.

Phlo finds out which warehouse the project was written for from dbt's `profiles.yml`. It reads the warehouse type and schema, and no passwords. If you have no `profiles.yml`, add `--from snowflake`, or `bigquery`, `databricks` or `postgres`.

## 2. Copy the project

```bash
uv run phlo dbt adopt ../analytics-dbt --source-schema raw
```

This copies the project into `workflows/transforms/dbt`. Choose another folder with `--into`. In the copy, Phlo changes the following:

| Part | What changes |
| --- | --- |
| Files | Generated files, `profiles.yml` and `.env` are left out. |
| Sources | The warehouse's database name is removed, so sources read from your lakehouse. |
| Models, seeds, snapshots | Their database settings are removed too. |
| Schemas | A model that would overwrite a source table of the same name gets a schema of its own, such as `raw_marts`. No other model moves. |
| SQL | Functions your lakehouse does not have, such as `IFF`, `NVL` and `DATEADD`, are rewritten where that is safe. `ref()`, `source()`, `var()` and `config()` stay as they are. |
| Incremental models | A model with a `unique_key` but no `incremental_strategy` gets the one your old warehouse used by default. |

The report then lists what is left for you:

- **Port by hand**: SQL that will not run, with a suggestion where there is one. Files with `{% if %}` or `{% for %}` blocks are always yours to change.
- **Notes**: settings that now do nothing, such as `snowflake_warehouse` and `cluster_by`, and a `require-dbt-version` that does not allow the version Phlo uses.
- **Source tables**: every table the project reads. Load each one, and name the asset that loads it with `phlo_asset_key`, so the models run after it:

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

As you fix the remaining files, run this to see what still would not work:

```bash
uv run phlo dbt portability
```

When that is clean, check the final SQL, with every macro filled in:

```bash
uv run phlo dbt compile
uv run phlo dbt portability --compiled
```

To check against other query engines, name them. For example, a project that runs on DuckDB now and may move to Trino later:

```bash
uv run phlo dbt portability --from duckdb --to duckdb --to trino
```

The check reads the SQL without running it, so it does not know your column types. A function that treats one type differently shows up only when the model runs.

## 4. Build it

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize --select '*'
```

The first command loads the models into Dagster. The second builds all of them and runs their tests. From here on, everything in [Transform with dbt](transform-with-dbt.md) applies.

If a model would overwrite a table that one of your sources reads, Phlo refuses to load the project and names both.

## Related

- [Transform with dbt](transform-with-dbt.md) for how dbt runs in Phlo.
- [Write a load in Python](ingest-data.md) and [Sync Fivetran connections](sync-fivetran-connections.md) for loading the source tables.
- [Run a puddle or a pond](run-a-puddle-or-pond.md) for the two stacks that use DuckDB.
