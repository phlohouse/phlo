# Choose your stack

A stack is the set of programs that store your tables, run your queries and start your loads. Phlo has three ready-made ones. This guide helps you pick one, and shows how to swap a part of it later.

## Pick a stack

| Stack | Choose it when | Needs Docker |
| --- | --- | --- |
| `puddle` | You work alone, on one machine | No |
| `pond` | A small team shares one machine | Yes |
| `lake` | Many people and tools use the data at once | Yes |

If you are not sure, start with a puddle. [One command](move-between-stacks.md) moves the project to a bigger stack later, with its tables. The code that loads and checks your data is the same on all three.

> Phlo 0.20 does not have the puddle and the pond yet. Until the next release, [install the newest version](../getting-started/install.md#use-the-newest-version-before-it-is-released).

Name the stack when you create the project. Without `--stack`, you get a lake:

```bash
uvx --from "phlo[defaults]" phlo init shop --stack pond
```

This is what each one contains:

| Part | `puddle` | `pond` | `lake` |
| --- | --- | --- | --- |
| Table format | DuckLake | DuckLake | Iceberg |
| Where the files are kept | A folder in the project | SeaweedFS | MinIO |
| List of tables | A SQLite file | PostgreSQL | Nessie |
| Runs SQL queries | DuckDB | DuckDB | Trino |
| Builds SQL models | Phlo Transform | Phlo Transform | dbt |
| Runs loads and schedules | DBOS | DBOS | Dagster |
| Observatory, Phlo's web page | [If you add it](run-a-puddle-or-pond.md#add-observatory-to-a-puddle) | Yes | Yes |

Only a lake can check new data on a private copy before it publishes it, which Phlo calls [write-audit-publish](../concepts/write-audit-publish.md). If you need that, or people approving data before it is published, choose a lake.

You can change two of these parts when you create the project, on any stack:

- `--orchestrator dagster`, `airflow` or `dbos` chooses what runs your loads and schedules.
- `--transform dbt` or `phlo-transform` chooses what builds your SQL models.

[Run a puddle or a pond](run-a-puddle-or-pond.md) has the steps for the two smaller stacks. [Your first pipeline](../getting-started/first-pipeline.md) uses a lake.

## Start from an example

A template gives the new project some example code. List the templates, then name one:

```bash
uvx --from "phlo[defaults]" phlo init --list-templates
uvx --from "phlo[defaults]" phlo init demo --template csv-batch
```

## Swap one part of a stack

The rest of this guide is for a project you already have. Most projects never need it.

Phlo calls each job in the stack a capability, and the package that does the job a provider. These are the providers on a lake:

| Capability | Job | Provider | Package |
| --- | --- | --- | --- |
| `orchestrator` | Runs loads and schedules | `dagster` | `phlo-dagster` |
| `table_store` | Writes tables | `iceberg` | `phlo-iceberg` |
| `catalog` | Keeps the list of tables | `nessie` | `phlo-nessie` |
| `object_store` | Keeps the files | `minio` | `phlo-minio` |
| `query_engine` | Runs SQL queries | `trino` | `phlo-trino` |
| `ingestion_provider` | Loads data | `dlt` | `phlo-dlt` |
| `quality_provider` | Checks data | `pandera` | `phlo-pandera` |
| `transformation` | Builds SQL models | `dbt` | `phlo-dbt` |

To keep the files in a bucket at Amazon, Google or Azure instead of MinIO, follow [Keep tables in your own bucket](keep-tables-in-your-bucket.md). For anything else, follow these steps.

### 1. Add the package

Run this in the project folder, with the package you want. The [package list](../reference/packages.md) says what each one does:

```bash
uv add phlo-clickhouse
```

### 2. Choose the provider

When two packages do the same job, say in `phlo.yaml` which one to use:

```yaml
capabilities:
  defaults:
    query_engine: clickhouse
```

### 3. Turn services on or off

A service is a program that runs in Docker. To turn one on or off, name it in `phlo.yaml`:

```yaml
services:
  postgrest:
    enabled: false
```

### 4. Apply the change

```bash
uv run phlo services init
uv run phlo services start
```

### 5. Check it

```bash
uv run phlo doctor
uv run phlo services status
```

`phlo doctor` lists the providers it found and names any problem. `phlo services status` shows which services are running.

## Read Iceberg tables with DuckDB too

On a lake, you can add DuckDB and query the same tables from your own machine, without going through Trino:

```bash
uv add phlo-duckdb
uv run phlo duckdb query "SELECT count(*) FROM iceberg.raw.events"
```

There is nothing to set. DuckDB only reads here. Your loads and models keep using Trino.

If your project hides columns or rows from some users with `access_policies`, DuckDB hides them from everyone, because it has no user names.

## Related

- [Run a puddle or a pond](run-a-puddle-or-pond.md)
- [Move between stacks](move-between-stacks.md)
- [Run phlo on DBOS](run-phlo-on-dbos.md) and [Run phlo on Airflow](run-phlo-on-airflow.md)
- [Plugins and capabilities](../concepts/plugins-and-capabilities.md)
