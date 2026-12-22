# Choose your stack

This guide selects capability providers, installs the matching packages, and regenerates the project services from a declared stack.

## Before you start

- You have a project created with `phlo init` and can edit `phlo.yaml`.
- You know whether the project needs the default Iceberg lakehouse or another installed provider.
- You can install packages into the same environment that runs the `phlo` command.

## 1. Start from a template

List the templates provided by the installed packages, then choose the closest starting point:

```bash
uvx --from "phlo[defaults]" phlo init --help
uvx --from "phlo[defaults]" phlo init demo --template dbt-medallion
```

The current template set includes `minimal`, `basic`, `dbt-medallion`, `csv-batch`, `api-ingestion`, and `observability-demo`; `phlo-sling` adds `sling-replication`. The initialiser creates the workflow tree and the service configuration that the template declares.

## 2. Understand capability names

Providers register against neutral capability types rather than making asset code import a concrete implementation. The registry currently uses names including `table_store`, `catalog`, `object_store`, `query_engine`, `orchestrator`, `transformation`, `ingestion_provider`, `quality_provider`, `schema_migrator`, and `observability`.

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

DuckDB names the catalog `iceberg`, as Trino does, so a fully qualified name reads the same table on both engines, and `raw.events` resolves too. It reads the catalog's default branch and only reads: pipelines and dbt keep writing with Trino and PyIceberg, so `query_engine` stays `trino`. Notebook SQL and previews that run on DuckDB apply `access_policies` to everyone, as on the DuckLake stack.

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

- [Run phlo without Docker on DBOS](run-phlo-on-dbos.md) for one machine and no services.
- [Ingest data](ingest-data.md) for capability overrides on an asset.
- [Expose data](expose-data.md) for optional API and BI providers.
- [Packages](../reference/packages.md) for package support and contribution details.
