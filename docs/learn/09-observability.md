# Observability

Observability means being able to tell what is going on inside a system from the outside. For data there are two questions: did it run, and is the data any good? A run can be green while the table is two days old.

This page shows where to look, starting with the question you have.

## Is everything up to date?

```bash
uv run phlo status
```

This lists every asset, when it was last built and whether it is late. In your project, `freshness_hours=(1, 24)` means late after one hour and an error after 24, so `dlt_events` may well be late by now.

![A table with freshness_hours=(6, 24) is fine for 6 hours after its last load. From then on it is late and Phlo warns. After 24 hours the check fails.](../images/freshness.svg)

## What is happening right now?

```bash
uv run phlo logs
```

You see runs in progress, and anything unusual in the last hour: a failed run, far more rows than normal, a service that stopped.

## What did this run do?

```bash
uv run phlo logs --run last
```

You see the steps of the newest run, how long each took and how many rows it handled. For a run that failed, it ends with the cause.

## Is it getting slower or bigger?

```bash
uv run phlo metrics asset dlt_events
```

One run tells you little. A list of them shows a trend.

## Where does this number come from?

If a chart looks wrong, you want to know which tables it was built from. The path from source to chart is called *lineage*. Dagster's asset graph shows it for your project. For more detail, add a package:

```bash
uv add phlo-lineage
uv run phlo services restart
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo lineage inspect dlt_events
```

## Tell me when it breaks

You will not look at all this every day. One line in `phlo.yaml` sends a message to Slack or by email when a run or a check fails: see [Send alerts](../guides/send-alerts.md). Set this up as soon as someone else depends on your data.

## All of it in a browser

Observatory, at `http://localhost:3001`, shows the same information: tables, runs, checks and lineage. **Home** tells you first whether you need to do anything. This one is from a small shop, where one load has failed:

![Observatory's Home page: one problem is holding up one of eight tables. One of 41 rows failed a check, so nothing was written. Below are the tables, the runs of the last 24 hours and the services.](../images/observatory-home.png)

Larger teams often already have a system for logs and charts, such as Grafana. Phlo can send its data there: see [Add observability](../guides/add-observability.md). You do not need it to begin with.

## More about the idea

[Observability](../concepts/observability.md), [Freshness and service levels](../concepts/freshness-and-service-levels.md) and [Lineage](../concepts/lineage.md).

## Next

[Incidents and debugging](10-incidents-and-debugging.md) uses these commands on a real failure.
