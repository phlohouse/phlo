# Orchestration

You have a load, a model that reads it, and an export that reads the model. Something has to start them, in that order, every day, and has to do something sensible when one fails. That is orchestration.

![At 06:00 orders and customers are loaded side by side. Cleaning orders fails, so daily revenue and the export for finance do not start. The customer list, which does not need orders, is built.](../images/run-in-order.svg)

## Why a clock is not enough

You could load at 06:00, build at 07:00 and export at 08:00. That works until the load takes an hour and ten minutes. Then the model is built from yesterday's rows, the export sends them, and everything is green.

An orchestrator knows what depends on what. It starts the model when the load has *succeeded*, not when the clock says so. It also:

- runs things side by side when they do not need each other
- holds back only what depends on a failure
- tries again when the cause is probably temporary
- keeps a record of every run.

## The graph

Draw each table as a box, and an arrow to each table that needs it. You get a graph without loops, since a table cannot be made from itself. The full name is *directed acyclic graph*, and people say DAG.

There are two ways to give an orchestrator that graph:

- **Tasks.** You list steps: run this script, then that one. The orchestrator knows about scripts, and nothing about tables.
- **Assets.** You say which tables should exist and what each is made from. The order follows from that.

## How Phlo does it

Phlo uses assets. You never write the order down. A dbt model that says `source('raw', 'events')` runs after the load that writes `raw.events`.

Put the schedule on the load:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    group="csv",
    validation_schema=EventsSchema,
    cron="0 6 * * *",
)
def csv_events(partition_date: str): ...
```

A model needs the same `cron` to be rebuilt after the load. You set it once for all models, in [dbt](../guides/transform-with-dbt.md#8-rebuild-it-every-day) or in [Phlo Transform](../guides/transform-with-phlo-transform.md#rebuild-models-on-a-schedule). Phlo then runs them in order, and leaves out a model whose load failed.

To build a model and everything it needs yourself, in order:

```bash
uv run phlo materialize --select "+event_summary" --partition 2025-01-15
```

The program that does the work is Dagster on a lake, and DBOS on a puddle or a pond. If your company already has Airflow, [use that](../guides/run-phlo-on-airflow.md). Your code is the same with all three.

## Good habits

- **Give the date as input**, and never use "today" in the code. Then you can run last Tuesday again. See [Retries without duplicates](retries-without-duplicates.md).
- **Make steps small.** When one fails, less has to be done again.
- **One table for each step.** Then a red box tells you which table is wrong.

## Related

- [Assets, partitions, and schedules](assets-partitions-and-schedules.md) for the commands
- [Orchestration with Dagster](../learn/05-orchestration-with-dagster.md) to try it
- [Lineage](lineage.md)
