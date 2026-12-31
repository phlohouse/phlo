# Choose your stack

A stack is the set of programs that store your tables, run your queries and start your loads. phlo has three ready-made ones. This guide helps you pick one, and shows how to swap a part of it later.

## Pick a stack

| Stack | Choose it when | Needs Docker |
| --- | --- | --- |
| `puddle` | You work alone, on one machine | Only for [some tools](add-a-tool.md#on-a-puddle), if you add them |
| `pond` | A small team shares one machine | Yes |
| `lake` | Many people and tools use the data at once | Yes |

`phlo init` makes a puddle unless you name another stack. If you are not sure, start there. [One command](move-between-stacks.md) moves the project to a bigger stack later, with its tables. The code that loads and checks your data is the same on all three.

To create a pond or a lake, name it with `--stack` when you create the project:

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack pond
```

This is what each one contains:

| Part | `puddle` | `pond` | `lake` |
| --- | --- | --- | --- |
| Table format | DuckLake | DuckLake | Iceberg |
| Where the files are kept | A folder in the project | SeaweedFS | MinIO |
| List of tables | A SQLite file | PostgreSQL | Nessie |
| Runs SQL queries | DuckDB | DuckDB | Trino |
| Builds SQL models | phlo-transform | phlo-transform | dbt |
| Runs loads and schedules | DBOS | DBOS | Dagster |
| Observatory, phlo's web page | [If you add it](run-a-puddle-or-pond.md#add-observatory-to-a-puddle) | Yes | Yes |

Only a lake can check new data on a private copy before the data goes live. phlo calls this [write-audit-publish](../concepts/write-audit-publish.md). If you need that, or people approving data before it goes live, choose a lake. On a lake, `phlo init` asks whether you want it, and leaves it off unless you say yes. In a script, pass `--wap`.

You can change two of these parts when you create the project, on any stack:

- `--orchestrator dagster`, `airflow` or `dbos` chooses what runs your loads and schedules.
- `--transform dbt` or `phlo-transform` chooses what builds your SQL models.

[Try phlo in ten minutes](../getting-started/first-pipeline.md) uses a puddle, and also has [the steps for a lake](../getting-started/first-pipeline.md#do-it-on-a-lake). [Run a puddle or a pond](run-a-puddle-or-pond.md) says more about the two smaller stacks.

## Start from an example

A template gives the new project some example code. List the templates, then name one:

```bash
uvx --python 3.14 --from "phlo[puddle,dbt] @ git+https://github.com/phlohouse/phlo" phlo init --list-templates
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init demo --template csv-batch
```

The template `online-shop` is the project of the [course](../learn/index.md). The templates `basic` and `dbt-medallion` use dbt, so make those with `phlo[puddle,dbt]` in place of `phlo[puddle]`.

### Complete projects

The repository has complete projects that you can run and read. Most come with their own sample data, so you do not need accounts or passwords. They use the version of phlo in the same repository, so download all of it and run them where they are:

```bash
git clone https://github.com/phlohouse/phlo
cd phlo/examples/lakehouses/ecommerce-replication
```

Then follow the README in that folder.

| Example | Look at it for | What it does |
| --- | --- | --- |
| [Retail Files](../../examples/lakehouses/retail-files/README.md) | A first complete example | Loads files and builds tables from them |
| [Source to report](../../examples/lakehouses/source-to-report/README.md) | Going from source to report | Two pipelines, air quality and YouTube, each ending in a report |
| [E-commerce Replication](../../examples/lakehouses/ecommerce-replication/README.md) | Loading from a database | Copies tables from PostgreSQL, checks them and builds dbt models |
| [SaaS Product Analytics](../../examples/lakehouses/saas-product-analytics/README.md) | Loading from an API | Reads an API page by page, handles new columns and groups events into sessions |
| [Customer 360](../../examples/lakehouses/customer360/README.md) | Combining several sources | Matches the same customer across sales, support and marketing |
| [Customer 360 transform migration](../../examples/lakehouses/customer360-transform/README.md) | Moving from dbt to phlo-transform | The same project with both, so you can switch and compare |
| [IoT Telemetry](../../examples/lakehouses/iot-telemetry/README.md) | Sensor data | Cleans compressed readings, sums them up and makes the result ready for others |
| [Delta Portability](../../examples/lakehouses/delta-portability/README.md) | Delta Lake instead of Iceberg | A sensor pipeline that stores Delta tables |
| [ClickHouse Ops](../../examples/lakehouses/clickhouse-ops/README.md) | ClickHouse | Stores access logs and events in ClickHouse and reports on them |
| [Logistics Control Tower](../../examples/lakehouses/logistics-control-tower/README.md) | Mixed sources | Combines a database, an API and files into one set of shipment tables |
| [Market Data and FX](../../examples/lakehouses/market-data-fx/README.md) | Several APIs | Loads share prices and exchange rates |
| [Public Data Research](../../examples/lakehouses/public-data-research/README.md) | Public data | Loads several public-style APIs for research |
| [Healthcare Claims](../../examples/lakehouses/healthcare-claims/README.md) | Personal data | Healthcare claims with privacy rules and checks |
| [Federated Domains](../../examples/lakehouses/federated-domains/README.md) | Several teams | Keeps three teams' dbt projects in one phlo project |
| [Mission Control](../../examples/lakehouses/mission-control/README.md) | Observatory | Uploads a CSV, reviews it and tries a model before it goes live |
| [Polaris Streaming](../../examples/lakehouses/polaris-streaming/README.md) | Streaming | Reads from Kafka, with the Polaris catalogue |
| [WAP Failure Lab](../../examples/lakehouses/wap-failure-lab/README.md) | What happens when things fail | Breaks publishing on purpose, so you can see how it recovers |

For a program or a coding agent, [`catalog.json`](../../examples/lakehouses/catalog.json) lists the same examples.

## Swap one part of a stack

The rest of this guide is for a project you already have. Most projects never need it.

phlo calls each job in the stack a [capability](../concepts/plugins-and-capabilities.md). On a lake, these tools do the jobs:

| Capability | Job | Tool | Package |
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

### 2. Choose the tool

When two tools can do the same job, say in `phlo.yaml` which one to use:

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

`phlo doctor` lists the tools it found and names any problem. `phlo services status` shows which services are running.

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
- [Packages and capabilities](../concepts/plugins-and-capabilities.md)
