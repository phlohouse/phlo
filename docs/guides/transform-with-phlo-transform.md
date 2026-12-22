# Transform with Phlo Transform

This guide adds a native [Phlo Transform](https://github.com/phlohouse/phlo-transform) workspace to a Phlo project, materialises its models as assets with `phlo materialize`, and switches an existing dbt project onto the same asset graph without changing ingestion, schedules, or asset keys.

Phlo Transform is a workspace-native SQL compiler and engine. Unlike dbt, it infers dependencies from SQL relations, stores content-addressed state per model, and treats planning, tests, lineage, and promotion as engine primitives. A dbt project remains useful as a migration source: the engine ships a one-way translator and reports every resource as `CLEAN`, `REVIEW`, or `UNSUPPORTED`.

phlo-transform is a supported alternative to dbt on every stack: Trino on Iceberg and Nessie, and DuckDB on DuckLake. It can also build into ClickHouse and Snowflake. A puddle and a pond start on it; on a lake, dbt is the default.

## Start a project on phlo-transform

```bash
uvx --from "phlo[defaults]" phlo init shop --transform phlo-transform            # Trino, Iceberg, Nessie
uvx --from "phlo[defaults]" phlo init notes --stack pond                          # DuckLake, DuckDB
cd shop && uv sync
uv run phlo services init && uv run phlo services start
```

`--transform phlo-transform` adds the `phlo[transform]` extra, selects phlo-transform as the transformation provider in `phlo.yaml`, and writes an empty `phlo.toml` workspace with a `transforms/` folder for models.

You do not install the engine yourself. When the project uses phlo-transform, the package extends the Dagster and API images through their `phlo-runtime` [image extension point](write-a-plugin.md#extend-a-service-image): they copy the engine revision it is tested against from its published image (`ghcr.io/phlohouse/phlo-transform-engine`, pinned by commit and digest, for linux/amd64 and linux/arm64). Those two images are then built locally rather than pulled, which takes a few minutes; nothing is compiled. A project that does not use phlo-transform gets no stage at all and keeps the published images.

To run another engine commit, set `PHLO_TRANSFORM_REF` to its full SHA in `phlo.yaml` `env:`; the images then compile that commit, which takes 15 to 20 minutes the first time. An approved prebuilt binary in the build context (`PHLO_TRANSFORM_BINARY` with `PHLO_TRANSFORM_SHA256`) replaces both.

The provider takes its target from the project's query engine through the `SessionQueryEngine` capability, so there is nothing to configure:

- On Trino, models build in the engine's catalog. A non-main runtime ref gets its own catalog first. The Trino password, when there is one, is passed to the engine in its environment, never on the command line.
- On DuckLake, the engine opens an in-memory DuckDB, attaches the project's lake and builds the models into it. The engine bundles DuckDB 2.0, which must match the DuckDB the project resolves, because DuckLake catalogs refuse readers of another format version.
- On Snowflake (the `phlo-snowflake` query engine), models build in the account's database (`SNOWFLAKE_DATABASE` is the catalog). Account, warehouse, role and the credential reach the engine in its environment. Snowflake stores the tables in upper case, so `analytics.orders` is reachable unquoted from Snowflake worksheets.
- On ClickHouse, models build in the database named by each model's schema (`default_schema` in `phlo.toml`; leave `default_catalog` unset, because ClickHouse has no catalogs). The password travels in the engine's environment.
- Any other engine whose session names a dialect the engine binary ships an adapter for works the same way: its endpoint, user, password and named options reach the engine as `PHLO_<DIALECT>_*` variables.

phlo asks the installed engine which adapters and features it has (`phlo-transform capabilities --json`) rather than assuming them, so an engine built before a feature fails with reinstall guidance instead of misbehaving.

### Full refresh and daily partitions

Every transform asset supports a full refresh. Materializing it with a full refresh (the Observatory's full refresh action, or a `phlo/full_refresh_asset` run tag naming it) rebuilds the model from scratch: an incremental model recreates its table instead of applying its incremental step.

A model declared `-- @incremental partition=<column>` with one date column becomes a daily-partitioned asset. Each partition run rebuilds only that day: the model's rows are filtered to the day and replace that partition of the table. Backfills run one day per partition. A model whose table needs a full rebuild (for example after removing a column) refuses partition runs until you run a full refresh. Models with several partition columns, and every other model, stay unpartitioned.

On the command line:

```bash
uv run phlo transform run --select analytics.daily_orders --partition-key 2026-09-10
uv run phlo transform run --select analytics.orders --full-refresh
```

### Engine on the host

On a puddle, and whenever you use `phlo transform check|plan|run` on your own machine, phlo needs the engine there too. It downloads the pinned revision's program for your system (Linux, macOS or Windows; about 100 MB) from the same published image into `.phlo/bin` the first time, and checks it against the pinned digest. `phlo transform install` does the same ahead of time. `phlo transform install --from-source` builds it with Rust's `cargo` instead (15 to 20 minutes). A binary in `.phlo/bin` built for another operating system, such as a macOS build seen from a Linux container, is ignored, so it never shadows the engine in the images.

To add phlo-transform to an existing project, run `uv add "phlo[transform]"`, create `phlo.toml` as below, and run `phlo transform use phlo-transform` and `phlo services init`.

## 1. Create a workspace

A workspace is a directory containing `phlo.toml`. `phlo init --transform phlo-transform` puts it at the project root, with models in `transforms/` or `workflows/<name>/transforms/`. Other default locations are `transforms/`, `workflows/transforms/`, or any `phlo.toml` below them. Set `PHLO_TRANSFORM_ROOT` in `phlo.yaml` when you keep it elsewhere:

```yaml
env:
  PHLO_TRANSFORM_ROOT: workflows/transforms/native
```

```text
workflows/transforms/native/
  phlo.toml
  transforms/stg_orders.sql
  transforms/orders.sql
  tests/generated/orders_id_not_null.sql
```

```toml
[transform]
default_namespace = "analytics"
default_materialization = "table"
```

`transforms/stg_orders.sql`:

```sql
select order_id, customer_id, total_amount
from raw.orders
```

`transforms/orders.sql`:

```sql
select customer_id, count(*) as order_count, sum(total_amount) as revenue
from analytics.stg_orders
group by customer_id
```

Relations create dependencies; no `ref()` or model YAML is required. `phlo-transform check` compiles the graph and reports diagnostics.

## 2. Bind workspace sources to ingestion assets

The engine resolves `raw.orders` as a physical relation. Phlo also needs the asset that produces it, otherwise materializing the transform would not wait for ingestion and lineage would stop at the source. Declare the binding in the workspace:

```toml
[phlo_transform.sources]
"raw.orders" = "sling_orders"
```

This provider-owned table is ignored by the engine. It keeps the ingestion to transform edge when the native workspace replaces a dbt project, and `phlo transform status` continues to report the same asset counts.

## 3. Verify locally, then materialise

```bash
uv run phlo transform check
uv run phlo transform plan --select analytics.orders
uv run phlo transform run --select analytics.orders --adapter duckdb
uv run phlo transform test --select analytics.orders --adapter duckdb
```

`--adapter duckdb` without a DuckLake project builds into a local scratch DuckDB file, which needs no services. Without `--adapter`, the CLI targets the project's query engine, as orchestrated runs do:

```bash
uv run phlo transform run --select analytics.orders
```

In orchestrated runs the provider asks the active query engine for its session (`SessionQueryEngine`); a non-main ref is provisioned through `RefQueryCatalogManager` before the engine runs.

Materialise the assets through Dagster:

```bash
uv run phlo materialize stg_orders
uv run phlo materialize orders
```

Each model becomes one asset. The engine's run report supplies the materialization metadata, and each workspace test becomes an asset check on the model it targets. A failing model or test fails the asset run.

## 4. Switch an existing dbt project

Keep the dbt project where it is and translate it into a native workspace:

```bash
uv run phlo transform translate --from dbt --check
uv run phlo transform translate --from dbt --out workflows/transforms/native
```

`--check` writes nothing and classifies every model, source, and test. `--out` writes the smallest equivalent native workspace; `--overwrite` replaces existing files and `--verify` compile-checks the result. The translation manifest lands at `.phlo/migration/dbt-translation.json`.

Then carry the source bindings across. If the dbt sources already declare `meta.phlo_asset_key`, the binding is the same value; otherwise derive it from the ingestion asset name.

## 5. Choose the provider

A project can carry both representations. Select which one owns the transform graph:

```bash
uv run phlo transform use phlo-transform
uv run phlo services restart --service dagster-code

uv run phlo transform status
uv run phlo transform use dbt
uv run phlo transform use --unset
```

`phlo transform use` validates that the provider is installed and writes `.phlo/transformation-provider`. `PHLO_TRANSFORMATION_PROVIDER` overrides the marker for one process. With neither set, dbt owns the graph when a dbt project exists, and the native workspace owns it otherwise.

Use the native asset-key shape to keep keys stable across the switch. The default `leaf` mode emits the last dotted segment (`stg_orders`), which is the dbt model name; set `PHLO_TRANSFORM_ASSET_KEY=logical` to keep `analytics.stg_orders` instead. Schedules and downstream assets that reference model names keep working.

## 6. Inspect the transform graph in the Observatory

Both providers publish the same provider-neutral metadata to Dagster, so the Observatory experience survives a switch:

- The **Transform** page shows the active engine (`dbt` or `phlo-transform`) and lists the workspace, every compiled model, its materialization, target, content-hash version, blocking tests, sources, and last run. For phlo-transform, the last-run column also shows whether each model was built or skipped and the engine's reason.
- Each transformation asset's **Overview** tab has a Transform card with its engine, model identity, version transition, and the last run's action, reason, and check counts. Its **Lineage** tab shows column-level inputs from the engine's `explain` report.
- The workflow wizard's transform stage offers **Phlo Transform model**: a cleaned model over the new source (the newest row per key when you name a load timestamp, distinct rows otherwise) with not-null and unique tests on the key.
- `GET /api/v1/transform?env=<env>` returns the same inventory for automation and dashboards, including the active engine.

Start the Observatory alongside the project and open **Transform** in the navigation. The page reports an inactive provider with the `phlo transform use phlo-transform` command rather than an empty table.

## 7. Run evidence, lineage and backups

phlo-transform is part of phlo's blessed core next to dbt ([ADR 0126](../architecture/decisions/0126-phlo-transform-in-blessed-core.md)). A transform run reports itself like a dbt run:

- `transform.start` and `transform.end` hook events, with the relations each model wrote, reach the run-evidence store, catalogues and metric sinks.
- `lineage.edges` events connect each model to its upstream models and source assets, so lineage sinks draw the ingestion to transform edges.
- In a write-audit-publish run, the transform stage of the WAP evidence profile is filled by the project's transformation provider: `phlo-transform.transform` when `PHLO_TRANSFORMATION_PROVIDER` selects phlo-transform, `dbt.transform` for dbt.

The engine records each model's built version in `<workspace>/.phlo/transform/`. `phlo backup create` keeps that directory with the tables, and `phlo restore` puts both back, so the engine rebuilds what the restored tables lack instead of skipping models as up to date.

## 8. Prove parity before switching

Run both engines against identical raw data and compare every table. The [Customer 360 transform example](../../examples/lakehouses/customer360-transform/) does this with dbt-duckdb and DuckDB:

```bash
uv run phlo transform install
uv sync --group dev
uv run python scripts/verify_parity.py
```

The script prints row counts and unmatched rows per table, then exits non-zero if any table differs, including column types.

## Troubleshooting

- `no phlo-transform workspace found`: set `PHLO_TRANSFORM_ROOT` or create `phlo.toml`.
- `phlo-transform executable is missing`: in the stack, run `phlo services init` and `phlo services start --build` so the images copy the engine in. On the host, run `phlo transform install`, or set `PHLO_TRANSFORM_BIN`.
- `DuckLake catalog version mismatch`: the engine's bundled DuckDB and the project's `duckdb` package write different DuckLake formats. Keep the project on the DuckDB release the engine bundles (2.0).
- `multiple phlo-transform workspaces found`: keep one workspace per project, or point `PHLO_TRANSFORM_ROOT` at the intended one.
- `asset key collision`: two models share a leaf name. Set `PHLO_TRANSFORM_ASSET_KEY=logical`, or rename a model.
- The orchestrated graph did not change after `phlo transform use`: restart the Dagster service so definitions reload.
