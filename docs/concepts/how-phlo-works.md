# How phlo works

You write short Python functions and SQL files that say what data you want. phlo loads the data, checks it, stores it in tables, and keeps a record of what happened. This page follows one table from your code to a query.

## What is in a project

| Part | What it is for |
| --- | --- |
| `domains/` | Your code: what to load, how to check it, and how to turn it into other tables. |
| `phlo.yaml` | Settings for the project and its services. |
| `pyproject.toml` | The Python packages the project uses. |
| `.phlo/` | Files that phlo generates. You do not edit them. |

## One folder for each domain

A **domain** is everything about one topic, such as sales. It has a folder in `domains/`, with a part for each step:

```text
domains/sales/
├── ingest/      loads the data
├── transform/   turns it into other tables
├── checks/      says what must be true of them
├── metrics/     says how to count
├── reports/     shows the results
└── exports/     sends them to others
```

To see all there is about sales, open one folder. Make only the parts that you need. What is in the folder belongs to that domain, so Observatory lists its tables, reports and metrics under Sales. The code that loads and transforms is the domain's **pipeline**.

[Project files and templates](../reference/project-layout.md#the-folder-of-a-domain) says what goes in each part.

## What each service does

A new project is a puddle, the smallest of phlo's three [stacks](../guides/choose-your-stack.md). It runs without any services: DBOS runs your code, DuckDB answers queries, and the tables are files in the project.

A lake, the biggest stack, has a service for each job. `phlo services start` runs these on your machine in containers. A container is a program packed together with everything it needs, so you do not install each one yourself.

| Service | Job |
| --- | --- |
| Dagster | Runs your code, by hand or on a schedule, and shows what happened. |
| MinIO | Stores the files that tables are made of. |
| Nessie | Keeps the list of tables, and which files belong to each. This list is called the catalogue. |
| Trino | Answers SQL queries. |
| PostgreSQL | Stores the records of the other services. |
| Observatory | phlo's web page, where you look at tables, runs and checks. |

Your code is the same on every stack, and you can [swap each part](../guides/choose-your-stack.md#swap-one-part-of-a-stack).

## From code to table

![Your code and phlo run start a run in Dagster. The run fetches the rows, checks them and writes them. Bad rows stop at the check. Trino answers queries on the table, and Observatory shows it.](../images/how-phlo-works.svg)

Say your project has this function:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
)
def csv_events(partition_date: str): ...
```

1. **phlo reads your code.** It finds the function in `domains/` because of the line that starts with `@phlo`. It now knows of an *asset* called `dlt_events`. An asset is something phlo can build, usually one table. Nothing has run yet.
2. **You start a run**, with `phlo run dlt_events --partition 2025-01-15`, a click in Observatory, or a schedule. A *partition* is one slice of the data, here one day.
3. **Your function fetches the rows** for that day.
4. **phlo checks them** against `EventsSchema`. If they do not fit, the run stops and the table is not changed.
5. **phlo writes them** to the table `raw.events`. Rows with an `event_id` that is already there are updated, not added twice.
6. **phlo records the run**: how long each step took, how many rows it wrote, which checks passed.

You can then query the table:

```bash
uv run phlo query "select * from raw.events"
```

A SQL model that reads `raw.events` is an asset too. phlo knows that it depends on `dlt_events`, so it can build both in the right order.

## Which commands to use

Use `phlo run` to build things. The run is recorded, so you can see later what happened.

Commands such as `phlo dbt run` and `phlo sling run` do not make such a run. They are useful when you debug a query, but they leave no record.

## Settings and passwords

Put settings in `phlo.yaml`. phlo generates the passwords for its services and keeps them in `.phlo/secrets/`. Add your own, such as an API key, with `phlo secrets set`. See [Manage secrets](../guides/manage-secrets.md).

## Where to read next

- [The data engineering lifecycle](data-engineering-lifecycle.md), if the subject is new to you
- [Assets, partitions, and schedules](assets-partitions-and-schedules.md)
- [Write, audit, and publish](write-audit-publish.md), to check data before anyone sees it
- [Packages and capabilities](plugins-and-capabilities.md), if you want to swap or add parts
