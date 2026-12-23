# Orchestration with Dagster

So far you started every load yourself. Orchestration is having a program do that: at the right time, in the right order, with a record of what happened. In Phlo that program is Dagster.

Open it at `http://localhost:10006`.

## Assets, not scripts

A script says what to do. An *asset* says what should exist, such as "the table `raw.events`", and what it is made from.

That small difference is useful. Dagster can show you every table, when each was last built, and which others depend on it. If a table is wrong, you can see at once what else is wrong because of it.

![At 06:00 orders and customers are loaded side by side. Cleaning orders fails, so daily revenue and the export for finance do not start. The customer list, which does not need orders, is built.](../images/run-in-order.svg)

Select **Assets**, then `dlt_events`. You see the days that are loaded and the checks that ran.

## Runs

Each time Dagster builds something, that is a run. Select **Runs** and open the newest one. It shows which asset and day it was for, how long each step took, and the log.

When something fails, this is the place to look. The terminal shows the same:

```bash
uv run phlo logs --run last
```

## Run it on a schedule

Open `workflows/ingestion/csv/events.py` and add a line to the decorator:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
    freshness_hours=(1, 24),
    cron="0 6 * * *",
)
```

`cron` is a widely used way to write times. The five fields are minute, hour, day of the month, month and day of the week, and `*` means every. So this is 06:00 every day, in UTC. [crontab.guru](https://crontab.guru) translates others.

Restart the part of Dagster that reads your code:

```bash
uv run phlo services restart --service dagster-code
```

In Dagster, open **Automation**. The schedule is there. Each morning it loads the day before. Your computer has to be on at that time, so real projects run on a server.

Remove the line again if you do not want this.

## Other things that start a run

| What | When it starts a run |
| --- | --- |
| You | `phlo materialize`, or **Materialize** in Dagster |
| A schedule | At set times |
| A sensor | When something happens, such as a new file |
| A backfill | For each day in a range you give |

They all make the same kind of run, so you look at them in the same place.

## If something goes wrong

| You see | Do this |
| --- | --- |
| A new asset does not appear | Restart `dagster-code`. If it still does not, `uv run phlo doctor` shows errors in your code. |
| A schedule does not run | Check that it is switched on under **Automation**, and that the services were running. |
| A run is stuck | Open it and select **Terminate**. |
| Data changed but there is no run | Someone used a command that skips Dagster, such as `phlo dbt run`. |

## More about the idea

[Orchestration](../concepts/orchestration.md) and [Assets, partitions, and schedules](../concepts/assets-partitions-and-schedules.md).

## Next

[Transformation with dbt](06-transformation-with-dbt.md) adds a second table that depends on this one. [Assets, partitions, and schedules](../concepts/assets-partitions-and-schedules.md) lists every way to choose what to run.
