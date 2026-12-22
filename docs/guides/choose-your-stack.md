# Choose your stack

This guide picks one of three ready-made stacks, then shows how to swap a part of it for another provider.

## Pick a stack

| Stack | What is in it | For |
| --- | --- | --- |
| `puddle` | DuckLake tables on disk, DuckDB, phlo-transform, DBOS. No Docker | One person on one machine |
| `pond` | DuckLake in PostgreSQL and SeaweedFS, DuckDB, phlo-transform, DBOS, Observatory | A small team sharing one machine |
| `lake` (the default) | Iceberg, Nessie, MinIO, Trino, dbt, Dagster, Observatory | Many people and tools at once |

```bash
uvx --from "phlo[defaults]" phlo init shop --stack pond
```

Every stack takes another orchestrator (`--orchestrator dagster`, `airflow` or `dbos`) and another SQL engine for models (`--transform dbt` or `phlo-transform`). Your ingestion and quality code is the same on all three, and [one command](move-between-stacks.md) moves a project from one to another when it grows.

Only a lake has branches, so [Write-Audit-Publish](../concepts/write-audit-publish.md) and `approve=` need one. [Run a puddle or a pond](run-a-puddle-or-pond.md) covers the two smaller stacks in full. The rest of this guide is about choosing single providers.

## Before you start

- You have a Phlo project. If not, step 1 creates one.

## 1. Start from a template

Skip this step if you already have a project. Otherwise list the templates and start from the closest one:

```bash
uvx --from "phlo[defaults]" phlo init --list-templates
uvx --from "phlo[defaults]" phlo init demo --template dbt-medallion
cd demo
uv sync
```

The current template set includes `minimal`, `basic`, `dbt-medallion`, `csv-batch`, `api-ingestion`, and `observability-demo`; `phlo-sling` adds `sling-replication`. The initialiser creates the workflow tree and the service configuration that the template declares.

## 2. Understand capability names

Providers register against neutral capability types rather than making asset code import a concrete implementation. The registry currently uses names including `table_store`, `catalog`, `object_store`, `query_engine`, `orchestrator`, `transformation`, `ingestion_provider`, `quality_provider`, `schema_migrator`, and `observability`.

On a lake, these are the defaults:

| Capability | Default provider | Package |
| --- | --- | --- |
| `orchestrator` | `dagster` | `phlo-dagster` |
| `table_store` | `iceberg` | `phlo-iceberg` |
| `catalog` | `nessie` | `phlo-nessie` |
| `object_store` | `minio` | `phlo-minio` (or a bucket outside the stack: see [Keep tables in your own bucket](keep-tables-in-your-bucket.md)) |
| `query_engine` | `trino` | `phlo-trino` |
| `ingestion_provider` | `dlt` | `phlo-dlt` |
| `quality_provider` | `pandera` | `phlo-pandera` |
| `transformation` | `dbt` | `phlo-dbt` |

## 3. Install the packages

The default stack comes with `phlo[defaults]`, which new projects already depend on. Add any other package from the project directory:

```bash
uv add phlo-clickhouse
```

To install less than the default, replace `phlo[defaults]` in `pyproject.toml` with `phlo` and the packages from the table that you use, then run `uv sync`.

Phlo finds an installed package by itself. If the package brings a service, run `uv run phlo services init` again to add it to the stack.

## 4. Select a non-default provider

Use `PHLO_DEFAULT_CAPABILITIES` for project-wide provider selection when more than one package supplies a capability:

```bash
export PHLO_DEFAULT_CAPABILITIES='{"table_store":"iceberg","catalog":"nessie","query_engine":"trino"}'
```

The value is a JSON mapping from capability type to provider name. Asset-level `capabilities={...}` overrides can narrow the choice for one ingestion asset.

### Query Iceberg tables with DuckDB as well

A stack can run more than one query engine over the same tables. Add DuckDB to the default stack and it reads the Iceberg tables in-process, through the same REST catalog and object store that PyIceberg uses, with no extra settings:

```bash
uv add phlo-duckdb
uv run phlo duckdb query "SELECT count(*) FROM iceberg.raw.events"
```

DuckDB names the catalog `iceberg`, as Trino does, so a fully qualified name reads the same table on both engines, and `raw.events` resolves too. It reads the catalog's default branch and only reads: pipelines and dbt keep writing with Trino and PyIceberg, so `query_engine` stays `trino`. Notebook SQL and previews that run on DuckDB apply `access_policies` to everyone, as on a puddle or a pond.

## 5. Regenerate infrastructure

Declare service overrides in `phlo.yaml`, then regenerate `.phlo/`:

```yaml
infrastructure:
  services:
    observatory:
      enabled: true
    postgrest:
      enabled: false
```

```bash
uv run phlo services init
uv run phlo services list
uv run phlo services start
```

`services init` renders the installed service definitions and overrides into `.phlo/`. `services list` shows which service plugins are available before Docker starts.

## Verify

```bash
uv run phlo doctor
uv run phlo services status
```

The doctor report shows discovered providers and the status table shows only the enabled services as running or healthy. A capability conflict is an installation or default-selection problem, not a workflow-code problem.

## Related

- [Move between stacks](move-between-stacks.md) for a project that has outgrown its stack.
- [Run phlo without Docker on DBOS](run-phlo-on-dbos.md) for one machine and no services, or for a stack with a lighter orchestrator.
- [Ingest data](ingest-data.md) for capability overrides on an asset.
- [Expose data](expose-data.md) for optional API and BI providers.
- [Packages](../reference/packages.md) for package support and contribution details.
