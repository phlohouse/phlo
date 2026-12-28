# Add observability

Phlo already keeps a record of every run: use `uv run phlo logs` and Observatory to read it. This guide shows how to add more. You get a place outside Observatory that keeps logs, timings and measurements, with charts and search.

Observatory looks the same with or without these tools. Each tool either has its own website or has no page at all.

Most projects do not need this at first. Add it when you want to look back over weeks, compare services, or make your own charts.

If you only want a message when something fails, you do not need this guide. See [Send alerts](send-alerts.md).

## Choose what to add

| Choice | What you get | State |
| --- | --- | --- |
| ClickStack | The logs, timings and measurements of your runs and of the Phlo API, with one website to search them. | Supported |
| Grafana, Prometheus and Loki | Charts of the services in Grafana, measurements in Prometheus, the logs of every service in Loki. Choose it if you already know Grafana. | Preview: expect rough edges |
| phlo-observe | A record of each step of your runs, which your own programs can read over HTTP. It has no page to look at. | Supported |
| A system you already have | Phlo sends its data there. | Depends on the system |

If you are not sure, choose ClickStack. It is the shortest to set up.

## Add ClickStack

In your project's folder:

```bash
uv run phlo services add clickstack
```

Your runs and the Phlo API now send their data to it. This includes the runs that you start with `phlo materialize`. You do not have to set anything else.

Load something, so that there is data to see:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

Then open `http://localhost:18080`. The first time, it asks you to create an account. Search for `dlt_events` to find the run you just made.

Each run, and each step in it, has a line that says how it ended, such as `dlt_events (2025-01-15) finished in 2.3 s, 20 rows`. If a step failed, its line shows the error. Open one of these lines and choose **View Trace** to see the whole run. You see every step, and how long each part of it took.

If your project has a sign-in, you can also see who signed in, and every request that was refused. Each sign-in adds one line. The pages that the person opens do not add more lines. To keep a record of everything that people do, turn on the [audit trail](../reference/auth-and-access.md#record-who-did-what).

You can also query the logs with SQL. This counts the lines from each service:

```bash
uv run phlo clickstack query "SELECT ServiceName, count() FROM default.otel_logs GROUP BY 1"
```

## Add Grafana, Prometheus and Loki

```bash
uv run phlo services add grafana
```

This brings Prometheus, Loki and Alloy too, because Grafana shows what they collect. Grafana has two dashboards in the folder called Phlo Lakehouse. They are made for a lake.

Open Grafana at `http://localhost:3003` and sign in as `admin`. This shows the password that Phlo made for your project:

```bash
uv run phlo secrets get GRAFANA_ADMIN_PASSWORD
```

What each one does:

| Service | Address | What it does |
| --- | --- | --- |
| Grafana | `http://localhost:3003` | Shows charts and logs |
| Prometheus | `http://localhost:9090` | Keeps measurements for 30 days. They come from the services that provide them, such as Trino, MinIO, Nessie and the Phlo API |
| Loki | `http://localhost:3100` | Stores logs. It has no page of its own: read them in Grafana |
| Alloy | `http://localhost:12345` | Collects the logs of this project's services and passes them to Loki |

If another program already uses one of these ports, [change it](../reference/configuration.md).

## Add phlo-observe

Choose this only if you write a program that needs to know what happened in your runs. It saves each step in its own database. A step can be a load, a model or a check.

```bash
uv run phlo services add phlo-observer
uv run phlo materialize dlt_events --partition 2025-01-15
curl http://localhost:10010/v1/runs
```

The last command lists the runs made since you added phlo-observe. To see the steps of one run in order, put its `run_id` in place of `RUN_ID`:

```bash
curl http://localhost:10010/v1/runs/RUN_ID/timeline
```

Observatory does not use any of this data. When you open a run in Observatory, the steps and log you see come from Phlo's own records.

## Send data to a system you already have

Many systems accept OpenTelemetry, a common format for logs, timings and measurements. Add the package:

```bash
uv run phlo services add otel
```

Then give the two Dagster services the address of your system. If `phlo.yaml` already has a `services:` section, add these lines under it instead of writing `services:` twice. The address must be one that the containers can reach, so not `localhost`:

```yaml
services:
  dagster:
    environment:
      OTEL_EXPORTER_OTLP_ENDPOINT: http://collector.example.com:4317
      OTEL_TRACES_EXPORTER: otlp
      OTEL_METRICS_EXPORTER: otlp
      OTEL_LOGS_EXPORTER: otlp
  dagster-code:
    environment:
      OTEL_EXPORTER_OTLP_ENDPOINT: http://collector.example.com:4317
      OTEL_TRACES_EXPORTER: otlp
      OTEL_METRICS_EXPORTER: otlp
      OTEL_LOGS_EXPORTER: otlp
```

`dagster` does the runs you start with `phlo materialize`, and `dagster-code` does the ones started by a schedule or in the browser. The three lines ending in `otlp` choose what to send: timings (called traces), measurements (metrics) and logs. Leave one out if you do not want it. Apply the change:

```bash
uv run phlo services init
uv run phlo services restart
```

If your system needs a key, do not write it in `phlo.yaml`. Store it with your project's secrets, in the form your system asks for:

```bash
uv run phlo secrets set OTEL_EXPORTER_OTLP_HEADERS
```

## If nothing arrives

1. `uv run phlo services status`: every service you added should be healthy.
2. Make a new run. Data from before you added the services is not sent.
3. `uv run phlo logs`: look for an error about sending data.

## Related

- [Send alerts](send-alerts.md)
- [Monitor and debug](monitor-and-debug.md)
- [Packages](../reference/packages.md)
