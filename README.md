<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/readme-header-dark.png">
  <img src="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/readme-header.png" alt="phlo" width="900">
</picture>

# phlo

[![PyPI](https://img.shields.io/pypi/v/phlo.svg)](https://pypi.org/project/phlo/)
[![Python](https://img.shields.io/pypi/pyversions/phlo.svg)](https://pypi.org/project/phlo/)
[![CI](https://github.com/phlohouse/phlo/actions/workflows/ci.yml/badge.svg)](https://github.com/phlohouse/phlo/actions/workflows/ci.yml)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#status)

**A plug-and-play data lakehouse. One line installs it. A few more give you checked tables, SQL and Observatory, a web app to run it all.**

```bash
curl -fsSL https://phlohouse.com/install | bash
```

Or, if you have [uv](https://docs.astral.sh/uv/):

```bash
uv tool install --python 3.14 "phlo[puddle]"
```

A lakehouse keeps your tables as plain files and lets you query them with SQL. Usually you'd first choose a loader, a table format, a query engine, a scheduler and something to watch them with, and then make them all talk to each other. phlo arrives with all of that chosen and connected. It runs on your laptop, and when your data outgrows that, one command moves the project and its tables to Iceberg and Trino, in Docker.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/observatory-dark.png">
  <img src="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/observatory-light.png" alt="Observatory's home page for a small shop: all 11 tables are up to date, with revenue and orders for each day, what was loaded and how many checks passed.">
</picture>

## Your first table

Open a new terminal, then:

```bash
phlo init shop --template csv-batch
cd shop
phlo run dlt_events --partition 2025-01-15
phlo query "select * from raw.events"
phlo services add observatory           # then open http://localhost:3001
```

That's a working lakehouse, with a day of sample events in it. After the `curl` install, all of that took under 20 seconds on a Linux machine. If you installed with uv, the first command in a project also installs the project's packages.

The `curl` line installs `phlo` as one program of 2 MB, and you need nothing else first. It fetches the rest: Python, DuckDB, PostgreSQL, Observatory and phlo itself. That's about 165 MB to download and 1 GB on disk. `phlo self update` gets the next version of the program, and your projects stay on theirs until you upgrade them. For a machine without internet, there's one file with all of it inside.

The program is for Linux on x86-64, which includes WSL 2, and for Macs with Apple silicon. Both ways make the same project, so you can start with one and carry on with the other.

## Observatory: the whole lakehouse in one place

Tables, SQL, loads, runs, backups and upgrades are in one web app, instead of a page for each tool.

Take a change to the SQL behind a table. Edit it in Observatory and choose **Try it**. phlo builds the table, and every table that depends on it, on a private copy. Then it shows you which rows would change, with the old number beside the new one. Here, the line that leaves returned orders out of the sales is gone:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/observatory-change-dark.png">
  <img src="https://raw.githubusercontent.com/phlohouse/phlo/d8c3c2e5c50645c4bb10eb910ebab930c24593c2/.github/observatory-change-light.png" alt="A change to the table daily_sales in Observatory. One line of SQL is gone, 33 rows change and 11 are new, with each old number beside the new one. The buttons say Ask for a review and Put it live.">
</picture>

Ask someone to review it, put it live, and undo it if you were wrong. Until you put it live, everyone else still sees the old numbers.

That shop is the one you build in [the course](https://phlohouse.com/docs/learn). The rest of the lakehouse is there too:

- **Find out what's wrong.** Failed loads, failed checks and late tables are on Home, each with who is on it. Failed runs are grouped by cause.
- **Know your tables.** See the rows, checks, owner and history of each one, what it's built from, and what would go stale if it broke.
- **Work with the data.** Write SQL, define metrics and choose which graphs go on Home. Turn a CSV file into a checked table without writing code.
- **Run the place.** Add a tool, make a backup, upgrade phlo, change a password or give someone a role.
- **Ask Flo.** Flo is an optional AI helper that writes SQL and explains failed runs, with a model on your own computer or a hosted one.

## phlo-transform: SQL that knows what to rebuild

[phlo-transform](https://github.com/phlohouse/phlo-transform) is phlo's own engine for SQL models, written in Rust. A model is a file with a query in it, and the query becomes a table. There's no `ref()`, and no YAML file to keep beside it. This one, `gold/daily_sales.sql`, is the table in the picture above:

```sql
-- @key sold_on, city, category
-- @owner Finance
select
    s.ordered_on as sold_on,
    c.city,
    p.category,
    count(distinct s.order_id) as orders,
    sum(s.amount) as revenue
from gold.fct_sales as s
join gold.dim_customers as c on c.version_id = s.customer_version_id
join gold.dim_products as p on p.product_id = s.product_id
where not s.returned
group by s.ordered_on, c.city, p.category
```

`@key` says what makes a row unique, and phlo checks that it does.

phlo-transform reads the SQL and works out what depends on what. If neither a query nor its data has changed, it doesn't build the table again. It compares what the SQL means, so a new layout or an ordinary comment builds nothing. When you do change what `silver.orders` holds, the plan says what follows, and why (part of the output):

```text
$ phlo transform plan

Models (6) — 3 build, 3 skip, 0 cached
  SKIP   gold.dim_products            [table] gold.dim_products
           SQL, config, contract and inputs unchanged
  BUILD  silver.orders                [table] silver.orders
           SQL semantics changed
  BUILD  gold.fct_sales               [table] gold.fct_sales
           upstream version changed: silver.orders
  BUILD  gold.daily_sales             [table] gold.daily_sales
           upstream version changed: gold.fct_sales
```

It builds in DuckDB, Trino, ClickHouse and Snowflake. Coming from dbt? `phlo transform translate --from dbt --check` says which of your models it can translate, and changes nothing. Or [keep dbt](https://phlohouse.com/docs/guides/transform-with-dbt), which phlo runs as well.

## Bad rows don't get in

A load is a Python function that fills a table. Say what a good order looks like, and how to fetch a day of them (imports left out):

```python
class Orders(pa.DataFrameModel):
    order_id: int = pa.Field(unique=True)
    customer: str
    amount: float = pa.Field(gt=0)


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=Orders,
    group="shop",
)
def orders(partition_date: str):
    rows = pd.read_csv(f"data/orders-{partition_date}.csv")
    return dlt.resource(rows.to_dict(orient="records"), name="orders")
```

Then one order in Wednesday's file has a negative amount:

```text
$ phlo run dlt_orders --partition 2026-12-30

✗ dlt_orders failed

  Cause   PanderaContractValidationError: 1 of 2 rows failed: amount is not more than 0 (1)
          not retried: the same input fails the same way on every attempt

  phlo why dlt_orders        see what changed since it last worked
  phlo logs --run 21942fd2   see each step
```

Not one of Wednesday's rows reached the table. Everyone still sees the numbers up to Tuesday. Fix the file and run the day again. Run it twice by accident and nothing doubles.

## Start with a puddle, grow into a lake

| Stack | For | A new one has |
| --- | --- | --- |
| **puddle** (the default) | One person on one machine | DuckLake, DuckDB, phlo-transform, DBOS |
| **pond** | A small team on one machine | The same, with PostgreSQL and SeaweedFS |
| **lake** | Many people and tools at once | Iceberg, Nessie, Trino, dbt, Dagster, MinIO |

`phlo migrate stack lake` moves you up. It first lists any SQL that the new query engine won't accept, for you to fix, then copies every table and reads it back. Your loads stay as they are, unless they use a setting that a lake doesn't have. You keep your scheduler and the tool that builds your SQL models. Ponds and lakes run in Docker.

Or change one part. Schedule with Airflow. Store tables in Delta Lake or ClickHouse, or keep files in S3 (on a lake, Google Cloud or Azure too). Copy tables from your databases with Sling, read events from Kafka, or put Superset on top. [Choose your stack](https://phlohouse.com/docs/guides/choose-your-stack) shows how, and [Write a plugin](https://phlohouse.com/docs/guides/write-a-plugin) shows how to add a tool that phlo doesn't have yet.

## There's more

- **Let a coding agent in.** Add phlo's MCP server, which AI agents can connect to, and an agent can query your tables and ask for changes. A person approves them, unless you allow an action without that.
- **Upgrades that undo themselves.** phlo takes a backup first, and goes back to it if a step fails.
- **Lock it down when you share it.** A pond or a lake can have sign-in, access rules and encryption, each off until you turn it on. A puddle can be shared through Tailscale.

## Status

phlo is alpha and moves fast. Use it for prototypes and for data you can load again, because commands, settings and the project layout can still change in any release. Some packages are previews, including DBOS, which runs a puddle's loads, and SeaweedFS on a pond: see [Package support](https://phlohouse.com/docs/reference/package-support).

## Learn more

- [The course](https://phlohouse.com/docs/learn) builds a lakehouse for a small shop from an empty folder. Start here if data pipelines are new to you.
- [Try phlo in ten minutes](https://phlohouse.com/docs/getting-started/first-pipeline) if you have built them before.
- [Concepts](https://phlohouse.com/docs/concepts/how-phlo-works), [guides](https://phlohouse.com/docs/guides), [reference](https://phlohouse.com/docs/reference) and [complete example projects](https://github.com/phlohouse/phlo/tree/main/examples/lakehouses).

Related projects: [stencil](https://github.com/phlohouse/stencil) reads data out of Excel workbooks, [phlo-observe](https://github.com/phlohouse/phlo-observe) records what each run did, and [phlo-catalog](https://github.com/phlohouse/phlo-catalog) is a small data catalogue.

## Contribute

Issues and pull requests are welcome. Please open an issue before a large change. [CONTRIBUTING.md](.github/CONTRIBUTING.md) has the setup and the terms.

phlo, every `phlo-*` package here and `@phlohouse/ui`, Observatory's components, are under [AGPL-3.0-or-later](LICENSE). For a commercial licence, contact the maintainer through [GitHub](https://github.com/iamgp).
