# Try Phlo in ten minutes

You load a CSV file into a table and query it. You create a project, start the services it needs, run the load for one day, and read the rows back. It takes about ten minutes, most of it waiting for containers to start.

This page is for people who have built data pipelines before. If you have not, take [the course](../learn/index.md) instead: it explains more, and does not need Docker.

Before you start, [check that Phlo runs](install.md) and that Docker is running.

## Create the project

Create a project from the `csv-batch` template, then install its packages:

```bash
uvx --python 3.14 --from "phlo[defaults] @ git+https://github.com/phlohouse/phlo" phlo init my-lakehouse --template csv-batch
cd my-lakehouse
uv sync
```

The project now has its own copy of Phlo. Run every command from here on in the project directory, starting with `uv run`. These are the files you will use here:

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

The function returns the rows for one day. The decorator tells Phlo what to do with them: check each row against `EventsSchema` in `domains/csv/schemas.py`, then write the rows to a table named `events`. If a row with the same `event_id` is already there, it is updated. Phlo calls a function like this an *asset*, and each day it loads a *partition*.

## Start the local stack

Generate the runtime configuration, then start the services:

```bash
uv run phlo services init
uv run phlo services start
```

`phlo services init` writes the Docker Compose files and generates a password for each service, all under `.phlo/`. You do not edit these files. To read a password, use `uv run phlo secrets get NAME`.

![Dagster runs the files you write. MinIO and Nessie keep the tables. Trino answers questions about them, and Observatory shows them.](../images/project-and-services.svg)

The first start pulls images and can take a few minutes. When it returns, check that everything is healthy:

```bash
uv run phlo services status
uv run phlo doctor
```

`phlo services status` prints one row per service. Every `STATUS` should start with `Up`, and the services with health checks should read `(healthy)`:

```text
SERVICE          STATUS                    PORTS
dagster          Up 25 seconds (healthy)   0.0.0.0:10006->3000/tcp
dagster-daemon   Up 6 seconds              3000/tcp
minio            Up 48 seconds (healthy)   0.0.0.0:10001->9000/tcp, 0.0.0.0:10002->9001/tcp
nessie           Up 36 seconds (healthy)   0.0.0.0:10003->19120/tcp
postgres         Up 47 seconds (healthy)   0.0.0.0:10000->5432/tcp
trino            Up 31 seconds (healthy)   0.0.0.0:10005->8080/tcp
```

`phlo doctor` ends with a summary line such as `Summary: 14 ok, 0 warnings, 0 failures, 0 skipped` and exits with status 0 when every diagnostic passes. If a check fails, [Monitor and debug](../guides/monitor-and-debug.md) covers the common causes.

Open Dagster at `http://localhost:10006`. The asset graph shows one asset named `dlt_events`. Nothing has run yet.

## Run one partition

Ask Dagster to run the asset for one day. `phlo run` launches a Dagster run and streams its log to your terminal:

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

The day must be over. Phlo refuses today's date, because more data could still arrive.

The command streams the run log and ends with `Successfully ran dlt_events`. In Dagster, the `dlt_events` asset now shows a green materialisation for `2025-01-15`.

You can launch the same run from the Dagster UI. Select `dlt_events`, choose **Materialize**, and pick the `2025-01-15` partition.

## Read the table back

List the tables that the run created in the Nessie catalog:

```bash
uv run phlo tables list
```

The output lists one table, `raw.events`. The `raw` namespace is where ingestion assets land. Inspect it:

```bash
uv run phlo tables inspect raw.events
uv run phlo tables history raw.events
```

`inspect` shows the Iceberg schema: the columns of `EventsSchema`, then the bookkeeping columns that dlt and Phlo add, whose names start with `_`. `history` shows one version of the table, written by the run you launched.

To query the rows, open a Trino shell on the `iceberg` catalog and select from the table:

```bash
uv run phlo trino --catalog iceberg
```

```sql
SELECT event_id, name, value FROM raw.events;
```

Two rows come back:

```text
"1-2025-01-15","alpha","10"
"2-2025-01-15","beta","20"
```

`data/events.csv` has two records, and the asset appends the partition date to each id. Type `quit` to leave the shell.

## Stop the stack

When you are done, stop the containers. Data volumes survive a stop:

```bash
uv run phlo services stop
```

To delete the data as well, add `--volumes`.

## What you built

You have a pipeline that loads a CSV file, checks every row, and writes the result to an Iceberg table that Trino can query. Your own code is all in `domains/`. Everything Phlo generated is under `.phlo/` or in the containers. The `tests/` directory is still empty, and [Test a project](../guides/test-a-project.md) shows how to fill it.

## Make and debug one change

Change `data/events.csv` so the second row has a negative value, then tighten `domains/csv/schemas.py`:

```python
value: int = pa.Field(ge=0)
```

Run the same partition again. The run should fail validation and name the `value` constraint. Restore the positive value and rerun; the partition should succeed. The bad row never reached the table, because Phlo checks the rows before it writes them. If the error in your terminal is not enough to go on, read the full log with `uv run phlo services logs --service dagster`.

## Where to go next

- **Load your own data** into this project: [from an API](../guides/connect-your-first-api.md), [from files](../guides/load-files.md), or [from something else](../guides/ingest-data.md).
- **Do another job** in it: the [how-to guides](../guides/index.md) are sorted by what you want to do.
- **Learn the whole job**, from the first table to a server: [the course](../learn/index.md).
- **Find out what just happened**: [How Phlo works](../concepts/how-phlo-works.md).
