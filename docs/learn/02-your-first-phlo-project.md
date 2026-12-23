# Your first Phlo project

`phlo init` made a folder with files in it, and `phlo services start` started some programs. This page explains what they are, so that you know where to look and what you may change.

## The files

```text
my-lakehouse/
├── data/events.csv
├── phlo.yaml
├── pyproject.toml
├── workflows/
│   ├── ingestion/csv/events.py
│   └── schemas/csv.py
└── .phlo/
```

| File | What it is | Do you edit it? |
| --- | --- | --- |
| `data/events.csv` | The data to load. A real project would fetch it from somewhere. | Yes |
| `workflows/ingestion/csv/events.py` | Python code that reads the file and hands over the rows. | Yes |
| `workflows/schemas/csv.py` | The columns the rows must have. | Yes |
| `phlo.yaml` | Settings for the project. | Yes |
| `pyproject.toml` | The Python packages the project uses. `uv add` changes it for you. | Seldom |
| `.phlo/` | Files Phlo generates for the services, including passwords. | No |

Keep everything except `.phlo/secrets/` in git. Phlo has already told git to ignore what does not belong there.

## The services

A database, a scheduler and a query program have to run somewhere. Phlo runs each in a container: a program packed together with all it needs, kept apart from the rest of your computer. Docker runs the containers. You do not install the programs yourself, and when you stop them nothing is left running.

![Dagster runs the files you write. MinIO and Nessie keep the tables. Trino answers questions about them, and Observatory shows them.](../images/project-and-services.svg)

See what is running:

```bash
uv run phlo services status
```

Two have a page that you can open in a browser:

- **Dagster**, at `http://localhost:10006`, runs your code and shows each run.
- **Observatory**, at `http://localhost:3001`, shows your tables and lets you query them.

[How Phlo works](../concepts/how-phlo-works.md#what-each-service-does) says what the others are for.

## The code

Open `workflows/ingestion/csv/events.py`. The part that matters is this:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
    freshness_hours=(1, 24),
)
def csv_events(partition_date: str) -> object:
    events = pd.read_csv(Path("data/events.csv"))
    ...
```

The function, from `def` on, is ordinary Python. It says where the rows come from.

The lines above it, starting with `@`, are called a decorator. They tell Phlo what to do with the rows:

- put them in a table called `events`
- use the column `event_id` to tell rows apart
- check them against `EventsSchema`
- show them in a group called `csv`
- expect new data within 1 hour, and call it late after 24

With the decorator, the function becomes an *asset*: something Phlo can build. Its name is `dlt_events`, from the tool (dlt) and the table.

## Try it

Ask Phlo what would happen, without doing it:

```bash
uv run phlo materialize dlt_events --partition 2025-01-16 --dry-run
```

To *materialise* an asset is to build it. A *partition* is the day to load. Now do it:

```bash
uv run phlo materialize dlt_events --partition 2025-01-16
```

Open Dagster and select **Assets**, then `dlt_events`. It now has two days, the 15th and the 16th. Under **Runs** you find the run you just made, with its log.

Query the table again. It has four rows, two for each day:

```bash
uv run phlo trino query "select event_id, name, value from iceberg.raw.events"
```

## If something goes wrong

| You see | Do this |
| --- | --- |
| A command says it cannot find the project | `cd` into the project's folder first. |
| Phlo refuses the date | Use a day that is over. Today's data is not complete yet. |
| A service is not healthy | `uv run phlo doctor` says what is wrong and how to fix it. |
| Your change to a Python file has no effect | `uv run phlo services restart --service dagster-code` |

## Next

[Ingestion with dlt](03-ingestion-with-dlt.md) looks at what happens to the rows.
