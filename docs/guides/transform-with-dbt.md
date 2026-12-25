# Transform with dbt

A dbt model is a SQL query that dbt saves as a table or view. This guide adds a first model to a project, runs it and reads the result.

In Phlo you run models with `phlo materialize`, not with dbt's own commands. Each model appears in Dagster next to the table it reads, and dbt tests run as checks after it.

## Before you start

You need a project with its services running, and a table to read from. The example reads `raw.events`, which the load `dlt_events` writes. It has the columns `event_id`, `name` and `value`. Put your own names in their place. A puddle or a pond builds its models with [Phlo Transform](transform-with-phlo-transform.md), unless you create the project with `phlo init --transform dbt`. On a puddle or a pond, [two commands differ](index.md#about-the-examples).

To bring in a dbt project you already run on a warehouse, see [Adopt a dbt project](adopt-a-dbt-project.md).

To start a new project with sample dbt models already in it, use `phlo init --template dbt-medallion`.

## 1. Add the dbt project

If the project does not depend on `phlo[defaults]`, add `phlo-dbt` to it:

```bash
uv add phlo-dbt
```

Create a folder for the models:

```bash
mkdir -p workflows/transforms/dbt/models/silver
```

Create `workflows/transforms/dbt/dbt_project.yml`. Phlo looks for it there:

```yaml
name: my_lakehouse
version: 1.0.0
config-version: 2
profile: phlo
model-paths: ["models"]

models:
  my_lakehouse:
    +materialized: table
```

dbt writes files on each run that do not belong in git. List them in `workflows/transforms/dbt/.gitignore`:

```text
target/
dbt_packages/
logs/
.user.yml
```

dbt normally needs a `profiles.yml` with the connection details. Phlo writes that file for you. You can add other connections and comments to it, and Phlo keeps them.

## 2. Tell dbt about the table it reads

Create `workflows/transforms/dbt/models/sources.yml`. It names the table that your model reads:

```yaml
version: 2

sources:
  - name: raw
    database: iceberg
    schema: raw
    tables:
      - name: events
```

Phlo knows that `dlt_events` writes this table, so the model runs after it. If something other than one of Phlo's own loads writes a table, such as an asset you wrote straight in Dagster, name that asset under the table with `meta: {phlo_asset_key: my_asset}`.

`database: iceberg` is for the `lake` stack. On a puddle or a pond, leave that line out.

## 3. Write a model

Create `workflows/transforms/dbt/models/silver/event_summary.sql`:

```sql
{{ config(materialized='table') }}

select
    event_id,
    name,
    cast(value as integer) as value
from {{ source('raw', 'events') }}
where value is not null
```

The result is saved as the table `raw.event_summary`. To save every model in another schema, set `DBT_QUERY_SCHEMA`.

| In a model | What it does |
| --- | --- |
| `source('raw', 'events')` | Reads a table from `sources.yml`. |
| `ref('other_model')` | Reads the result of another dbt model, and runs after it. |
| `materialized='table'` | Saves the result as a table. |
| `materialized='view'` | Saves only the query, which runs again each time someone reads it. |

In Dagster the asset has the model's name, `event_summary`. Its group is the folder the file is in, `silver`.

## 4. Add a dbt test

Create `workflows/transforms/dbt/models/silver/schema.yml`. These two tests check that every row has an `event_id` and that none appears twice:

```yaml
version: 2

models:
  - name: event_summary
    columns:
      - name: event_id
        data_tests:
          - not_null
          - unique
```

## 5. Load the model into Dagster

`phlo dbt compile` checks that dbt can read your files and works out how the models depend on each other. `phlo materialize` uses the result by itself. To see the models on Dagster's own pages too, and to use them in schedules, restart `dagster-code`:

```bash
uv run phlo dbt compile
uv run phlo services restart --service dagster-code
```

Open `http://localhost:10006` and search for `event_summary`. You should see `dlt_events` feeding it, and two checks on it. No table exists yet.

## 6. Run the model

Models run for one day at a time, like the load does. Use the same day:

```bash
uv run phlo materialize event_summary --partition 2025-01-15
```

This builds the table and then runs the two tests.

Tests on a table in `sources.yml` run as checks of the asset that loads the table. If phlo knows no such asset, or several, they run with the first model that reads the table. As for models, `not_null`, `unique` and `relationships` stop the run when they fail, and other tests only warn.

After you change the columns of a seed file, or the SQL of an incremental model, rebuild the table from scratch. This replaces the whole table, so it takes no `--partition`:

```bash
uv run phlo materialize countries --full-refresh
```

Add `--dry-run` to see which tables it would replace. phlo refuses the rebuild if a selected asset does not support it. Loads from most sources do not, because their old rows may be gone at the source.

The commands `phlo dbt run` and `phlo dbt test` also exist. Use them only to debug a query. They leave no record in Dagster, so nobody can later see what ran.

## 7. Read the result

```bash
uv run phlo tables list
uv run phlo trino query "select event_id, name, value from iceberg.raw.event_summary limit 10"
```

You should see the rows of `events` with three columns. In Dagster, the run is green and both checks pass.

## 8. Rebuild it every day

The simplest is one time for the whole project. Then every load and model runs at that time, in the right order:

```yaml
# phlo.yaml
schedules:
  cron: 0 6 * * *
```

A `cron` on a load runs that load only. To rebuild your models after such a load, or at a time of their own, give them a `cron` in `dbt_project.yml`:

```yaml
models:
  my_lakehouse:
    +materialized: table
    +meta:
      phlo:
        cron: "0 6 * * *"
```

Each model then waits for the tables it reads, and is not built if one of them failed. Times are in the project's [time zone](../concepts/assets-partitions-and-schedules.md#time-zone), which is UTC until you choose one. To give one folder or one model another time, put the `+meta` lines under its folder, or `meta` in the model's own `config()`.

## Related

- [Sort and read texts with SQL](ask-a-model-in-sql.md), to have a language model sort reviews or tickets in a model.
- [Try a model change before it goes live](try-a-model-change.md) to see which rows and columns an edit changes.
- [Adopt a dbt project](adopt-a-dbt-project.md) to move an existing dbt project in.
- [Write a load in Python](ingest-data.md) for the raw table used by this model.
- [Add quality checks](add-quality-checks.md) for checks on ingestion assets.
- [Choose your stack](choose-your-stack.md) for query-engine and transformation packages.
- [Packages](../reference/packages.md) for `phlo-dbt` support details.
