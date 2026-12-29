# Transform with phlo-transform

[phlo-transform](https://github.com/phlohouse/phlo-transform) turns SQL files into tables, like dbt does. The main difference is that you write plain SQL. You do not need `ref()`, `source()` or a YAML file per model, because it works out from the table names which model reads which. It also skips a model when neither its SQL nor its input has changed.

It is a supported alternative to dbt, on Trino and on DuckDB. It can also build tables in ClickHouse and Snowflake. The two smaller stacks, [puddle and pond](run-a-puddle-or-pond.md), start with it. The `lake` stack starts with dbt, and you can switch an existing dbt project over later in this guide.

## Start a project

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init shop
cd shop
uv sync
```

This makes a puddle, which runs without Docker and queries with DuckDB. For a pond, add `--stack pond` to the `phlo init` command. For a lake, which uses Trino, add `--stack lake --transform phlo-transform`. A pond and a lake have services, so start those next. On a puddle, skip this step:

```bash
uv run phlo services init
uv run phlo services start
```

The first start builds Docker images (packaged copies of the programs) on your machine, which takes a few minutes.

To use phlo-transform in a project you already have, add the package, create the `phlo.toml` file from step 1, and then switch over:

```bash
uv add "phlo[transform]"
uv run phlo transform use phlo-transform
uv run phlo services init
uv run phlo services start
```

## 1. Write two models

`phlo init` creates a `phlo.toml` file at the top of the project. It says whether your models are saved as tables or views:

```toml
[transform]
default_materialization = "table"
```

Each `.sql` file in the `transform/` folder of a [domain](../reference/project-layout.md#the-folder-of-a-domain) is one model. A folder inside `transform/`, here `analytics`, is the schema that its models are saved in. The first model reads a table that you load, here `raw.orders`. Create `domains/shop/transform/analytics/stg_orders.sql`:

```sql
select order_id, customer_id, total_amount
from raw.orders
```

The second reads the result of the first. Create `domains/shop/transform/analytics/orders.sql`:

```sql
select customer_id, count(*) as order_count, sum(total_amount) as revenue
from analytics.stg_orders
group by customer_id
```

You do not have to say which load writes `raw.orders`. Every load tells phlo which table it writes, so the models run after it. If two loads write the table, the models run after both. Only a table that is written outside phlo's own loads needs [a line of its own](#a-table-that-phlo-cannot-place).

## 2. Check the models

The `phlo transform` commands run on your machine. The first one downloads the phlo-transform program for your system, about 100 MB, and keeps it in `.phlo/bin`.

Check the SQL, see what would be built, and build it:

```bash
uv run phlo transform check
uv run phlo transform plan --select analytics.orders
uv run phlo transform run --select analytics.orders
```

This builds in your project's lakehouse. To build a model without changing its real table, use [`phlo try run`](try-a-model-change.md).

## 3. Run them as assets

```bash
uv run phlo run stg_orders
uv run phlo run orders
```

Each model is one asset, named after its file. Each SQL file in the domain's `checks/` folder becomes a check on the model it tests, or on the last one to be built if it reads several. The run fails when a model or a test fails.

Not every problem has to stop the run. Put `-- @warn` at the top of a test, and the rows that it finds are a warning: the check shows them, and the models after it are built. A test that cannot run, for example because its SQL has a mistake, fails with that line or without. The models are still built, except the ones after a model that this test checks.

```sql
-- @warn
select * from analytics.orders where amount > 10000
```

A test that reads only tables that no model builds, such as `raw.orders`, runs before the models that read them, and none of those is built when it fails. It is a check on the first of them. If no model reads the table, phlo says so in its log, and `phlo transform test` still runs the test.

A model with a mistake in it stops only itself and the models that read it. Its run fails and says what the mistake is, and the other models are built. `phlo transform check` and a `phlo transform run` of everything fail until it is right.

In Observatory, the **Models** page lists every model under its domain, with its SQL, its columns, its checks and what depends on it. You can [change a model there](change-a-model.md).

To say which team owns a model, put `-- @owner sales` at the top of its file. phlo records the owner on the asset. A model is in the [domain](govern-a-data-product.md#say-which-domain-a-table-is-in) whose folder it is in.

## A table that phlo cannot place

If an asset that you wrote straight in Dagster writes a table, phlo cannot know that. Name the asset in `phlo.toml`, so that the models run after it:

```toml
[phlo_transform.sources]
"raw.stock" = "warehouse_stock"
```

On the left is the table, on the right the asset. A line here also wins over what the loads say.

## Rebuild models on a schedule

The simplest is one time for the whole project. Then every load and model runs at that time, in the right order:

```yaml
# phlo.yaml
schedules:
  cron: 0 6 * * *
```

A `cron` on a load runs that load only. To rebuild your models after such a load, or at a time of their own, give them a `cron` in `phlo.toml`:

```toml
[phlo_transform.schedules]
"*" = "0 6 * * *"
```

Each model then waits for the tables it reads, and is not built if one of them failed. Times are in the project's [time zone](../concepts/assets-partitions-and-schedules.md#time-zone), which is UTC until you choose one.

The name on the left is a model, such as `analytics.orders`, or a pattern, such as `gold.*`. If several lines fit a model, the last one counts. phlo refuses a line that fits no model. `"never"` in place of a time keeps a model out of every schedule.

## Promise a model's columns

A contract lists the columns that a model must have, with their types. If a change breaks it, the model is not built. This writes one from the columns that the model has now:

```bash
uv run phlo transform contract analytics.orders
```

It goes into `contracts/analytics.orders.toml`:

```toml
[model."analytics.orders".contract]
enforced = true

[model."analytics.orders".columns]
customer_id = { type = "bigint" }
order_count = { type = "bigint" }
revenue = { type = "decimal" }
```

`--dry-run` only shows it. Read it, and take out the columns that you do not want to promise. If the model already has a contract, the command changes nothing and names the columns that the contract leaves out. [Schema changes and contracts](../concepts/schema-changes-and-contracts.md) says when this is worth it.

phlo reads every `.toml` file in `contracts/`, so you can also divide them in another way. A contract in `phlo.toml` works too, but one model can have its contract in one place only.

## Split phlo.toml

`phlo.toml` can include other files. The list goes above the first `[section]`:

```toml
include = ["config/*.toml"]

[transform]
default_materialization = "table"
```

Each file has the same sections as `phlo.toml`. The rules are those of [`phlo.yaml`](../reference/configuration.md#split-phloyaml): paths stay inside the folder of `phlo.toml`, a setting can be in one file only, and an entry that finds no file is an error.

## Build one day at a time

To rebuild one day of a large table instead of all of it, put this line at the top of the model, with the name of its date column:

```sql
-- @incremental partition=order_date
```

The model then has one partition per day, and a run replaces only that day's rows. This works with one date column. Models with several partition columns are always built whole.

```bash
uv run phlo transform run --select analytics.daily_orders --partition-key 2026-09-10
```

Some changes, such as removing a column, need the whole table to be rebuilt. The daily runs refuse to start until you do that:

```bash
uv run phlo transform run --select analytics.daily_orders --full-refresh
```

In Observatory, open the table, choose **Update now** and then **Everything again**.

## Switch an existing dbt project

First see how much of the dbt project can be translated. This writes nothing:

```bash
uv run phlo transform translate --from dbt --check
```

It marks every model, source and test as `CLEAN` (translated as it is), `REVIEW` (translated, but read it) or `UNSUPPORTED` (you have to write it yourself). Then write the translated files:

```bash
uv run phlo transform translate --from dbt --out transforms
```

Your dbt files are not changed. If a source in your dbt `sources.yml` has a `phlo_asset_key` line because phlo cannot know what writes it, [name that asset in `phlo.toml`](#a-table-that-phlo-cannot-place) too.

A project can hold both. Choose which one runs. If the project runs on Dagster, restart it too:

```bash
uv run phlo transform use phlo-transform
uv run phlo services restart --service dagster-code
uv run phlo transform status
```

To go back, run `uv run phlo transform use dbt` and restart Dagster again. Assets keep their names in both directions, so schedules keep working. If `phlo.yaml` has a `PHLO_TRANSFORMATION_PROVIDER` line, change that line instead, because it counts first.

Before you rely on the new tables, compare them with the ones dbt built. The [Customer 360 transform example](../../examples/lakehouses/customer360-transform/) has a script that builds the same data with both and compares every table. In that example's folder, run:

```bash
uv run phlo transform install
uv sync --group dev
uv run python scripts/verify_parity.py
```

## Settings for each query engine

phlo-transform uses the query engine your project already has, with the same sign-in, so on Trino and DuckLake there is nothing to set.

- **DuckLake**: the DuckDB inside phlo-transform is version 2.0. Your project must use the same one, because DuckLake does not open files written for another version.
- **Snowflake**: models are built in the database named by `SNOWFLAKE_DATABASE`. Table names are upper case there, as Snowflake expects.
- **ClickHouse**: set `default_schema` in `phlo.toml` to the ClickHouse database to build in. Leave `default_catalog` out, because ClickHouse has no catalogues.

## Use another version of the program

The images contain the version that this release of phlo was tested with. To use another, set `PHLO_TRANSFORM_REF` to the full commit id under `env:` in `phlo.yaml`. The images then compile it, which takes 15 to 20 minutes the first time.

On your own machine, `uv run phlo transform install` downloads the tested version ahead of time. `uv run phlo transform install --from-source` compiles it instead, which needs Rust.

To put a program file you built yourself into the images, see [Extend a service image](write-a-plugin.md#extend-a-service-image). You name the file with `PHLO_TRANSFORM_BINARY` and its checksum with `PHLO_TRANSFORM_SHA256`.

## Back up

phlo-transform remembers what it has built in `.phlo/transform/`, next to `phlo.toml`. `phlo backup create` saves that folder with the tables, and `phlo restore` puts both back, so models are rebuilt correctly after a restore.

## If something goes wrong

| Message or problem | What to do |
| --- | --- |
| `no phlo-transform workspace found` | Create `phlo.toml`, or set `PHLO_TRANSFORM_ROOT` to the folder that holds it. |
| `multiple phlo-transform workspaces found` | Keep one `phlo.toml` per project, or set `PHLO_TRANSFORM_ROOT` to the one you want. |
| `phlo-transform executable is missing` | In a Dagster run: `phlo services init`, then `phlo services start --build`. On your machine: `phlo transform install`. |
| `DuckLake catalog version mismatch` | Use DuckDB 2.0 in the project. |
| `asset key collision` | Two models have the same file name. Rename one, or set `PHLO_TRANSFORM_ASSET_KEY=logical` to use the full name, such as `analytics.orders`. |
| Dagster still shows the old models after `phlo transform use` | Restart the `dagster-code` service. |

## Related

- [SQL models](../reference/sql-models.md), every line, setting and way to choose models.
- [Sort and read texts with SQL](ask-a-model-in-sql.md), to have a language model sort reviews or tickets in a model.
- [Transform with dbt](transform-with-dbt.md), the default.
- [ADR 0126](../architecture/decisions/0126-phlo-transform-in-blessed-core.md), why phlo supports both.
