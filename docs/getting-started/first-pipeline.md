# Try phlo in ten minutes

You load a CSV file into a table and query it. You create a project, run the load for one day, and read the rows back. Then you break the data on purpose, to see phlo stop it. It takes about ten minutes.

This page is for people who have built data pipelines before. If you have not, take [the course](../learn/index.md) instead: it explains more.

Before you start, [check that phlo runs](install.md). You do not need Docker.

phlo has three [stacks](../guides/choose-your-stack.md). A stack is the set of programs that store your tables, run your queries and start your loads. This page uses the smallest one, a *puddle*, which runs completely on your machine. [The steps for a *lake*](#do-it-on-a-lake), the biggest one, are at the end.

## Create the project

Create a project from the `csv-batch` template, then install its packages:

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init my-lakehouse --template csv-batch
cd my-lakehouse
uv sync
```

The project now has its own copy of phlo. Run every command from here on in the project directory, starting with `uv run`. These are the files you will use here:

```text
my-lakehouse/
├── data/events.csv
├── phlo.yaml
├── pyproject.toml
└── domains/
    └── csv/
        ├── ingest/events.py
        └── schemas.py
```

[Project files and templates](../reference/project-layout.md) lists the rest.

## Read the asset

Open `domains/csv/ingest/events.py`:

```python
from __future__ import annotations

from pathlib import Path

import dlt
import pandas as pd
import phlo

from domains.csv.schemas import EventsSchema


@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
    freshness_hours=(26, 48),
)
def csv_events(partition_date: str) -> object:
    events = pd.read_csv(Path("data/events.csv"))
    events["event_id"] = events["id"].astype(str) + "-" + partition_date
    rows = events.to_dict(orient="records")
    return dlt.resource(rows, name="events")
```

The function returns the rows for one day. The block above it, which starts with `@phlo`, is called a *decorator*. It tells phlo what to do with the rows: check each row against `EventsSchema` in `domains/csv/schemas.py`, then write the rows to a table named `events`. If a row with the same `event_id` is already there, it is updated. phlo calls a function like this an *asset*, and each day it loads a *partition*.

## Check the project

Check that your machine and your project are ready:

```bash
uv run phlo doctor
```

The output ends with `Everything is in order`. If a check fails, [Monitor and debug](../guides/monitor-and-debug.md) covers the common causes.

## Load one day

Run the asset for 15 January 2025:

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

The name of the asset, `dlt_events`, has two parts: `dlt` is the tool that loads the data, and `events` is the name of the table. You can only load a day that has ended. phlo refuses today's date, because more data could still arrive.

The first load takes a little longer, because phlo downloads the program that builds SQL models (SQL files that make new tables). The output shows what the run did:

```text
✓ dlt_events loaded  7.4 s

  Partition   2025-01-15
  Rows        2
  Checks      1 passed

  phlo query --tables        look at the data
  phlo logs --run db27efa0   see each step
```

To see the last run of every asset, and whether its data is late, run `uv run phlo status`.

## Read the table back

Query the table with SQL:

```bash
uv run phlo query "select event_id, name, value from raw.events"
```

```text
event_id      name   value
1-2025-01-15  alpha     10
2-2025-01-15  beta      20
```

`data/events.csv` has two records, and the asset appends the date to each id. The table is in `raw`, the schema where loads put their tables. A schema is a named group of tables.

List your tables, then look at the columns and the versions of `raw.events`:

```bash
uv run phlo tables list
uv run phlo tables inspect raw.events
uv run phlo tables history raw.events
```

After your own columns, `inspect` lists the ones that dlt and phlo add. Their names start with `_`, and they say when and by which run a row was loaded.

## Break it on purpose

Open `domains/csv/schemas.py` and change the `value` line, so that a negative value is not allowed:

```python
value: int = pa.Field(ge=0)
```

Change the last line of `data/events.csv` to `2,beta,-20`, and load the same day again:

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

The run fails, and names the rule:

```text
✗ dlt_events failed

  Cause   PanderaContractValidationError: 1 of 2 rows failed: value is not at least 0 (1)
          not retried: the same input fails the same way on every attempt

  phlo why dlt_events        see what changed since it last worked
  phlo logs --run 16ed47c9   see each step
```

Query the table again. The old row is still there, with the value `20`. The bad row never reached the table, because phlo checks the rows before it writes them. Change `-20` back to `20` and load the day once more. The run succeeds, and the table still has two rows.

## What you built

You have a pipeline that loads a CSV file, checks every row, and writes the result to a table that you can query with SQL. Your own code is all in `domains/`. The tables are under `.phlo/`, so deleting that folder deletes your data. The `tests/` directory is still empty, and [Test a project](../guides/test-a-project.md) shows how to fill it.

## Do it on a lake

A lake runs a separate program for each job, so that many people and tools can use the data at once. These programs run in containers, so you need [Docker or Podman](install.md#use-docker-or-podman). The first start takes a few minutes. Your code stays the same.

![Dagster runs the files you write. MinIO and Nessie keep the tables. Trino answers questions about them, and Observatory shows them.](../images/project-and-services.svg)

1. Go back to the folder that contains `my-lakehouse`. Create a new project with `--stack lake`:

   ```bash
   uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init my-lake --stack lake --template csv-batch
   cd my-lake
   uv sync
   ```

2. Generate the Docker Compose files and a password for each service, then start them:

   ```bash
   uv run phlo services init
   uv run phlo services start
   ```

   All of it goes under `.phlo/`, and you do not edit those files. To read a password, use `uv run phlo secrets get NAME`.

3. Check that everything is healthy:

   ```bash
   uv run phlo services status
   uv run phlo doctor
   ```

   Every `STATUS` should start with `Up`. The ports are in the same table. Dagster, which runs the loads, has its web page at `http://localhost:10006`.

4. Load the day and read it back, with the same commands as on a puddle:

   ```bash
   uv run phlo run dlt_events --partition 2025-01-15
   uv run phlo query "select event_id, name, value from raw.events"
   ```

   You can also start the run in Dagster: select `dlt_events`, choose **Materialize**, and pick the day.

5. When you are done, stop the services. The data stays, unless you add `--volumes`:

   ```bash
   uv run phlo services stop
   ```

You do not have to choose now. Later, [one command](../guides/move-between-stacks.md) moves a puddle to a lake, with its tables.

## Where to go next

- **See your puddle in a browser**: in `my-lakehouse`, run `uv run phlo services add observatory`. This adds [Observatory](../guides/run-a-puddle-or-pond.md#add-observatory-to-a-puddle), phlo's web page, without Docker.
- **Load your own data** into this project: [from an API](../guides/connect-your-first-api.md), [from files](../guides/load-files.md), or [from something else](../guides/ingest-data.md).
- **Do another job** in it: the [how-to guides](../guides/index.md) are sorted by what you want to do.
- **Learn the whole job**, from the first table to a server: [the course](../learn/index.md).
- **Find out what just happened**: [How phlo works](../concepts/how-phlo-works.md).
