# Add observability

Phlo already keeps a record of every run: use `uv run phlo logs` and Observatory to read it. This guide adds more: a place that collects the logs, timings and measurements of all services, with charts and search.

Most projects do not need this at first. Add it when you want to look back over weeks, compare services, or make your own charts.

If you only want a message when something fails, you do not need this guide. See [Send alerts](send-alerts.md).

## Choose what to add

| Choice | What you get | State |
| --- | --- | --- |
| ClickStack | Logs, timings and measurements in one database, with one web page to search them. | Supported |
| Grafana, Prometheus and Loki | Charts in Grafana, measurements in Prometheus, logs in Loki. Choose it if you already know Grafana. | Preview: expect rough edges |
| A system you already have | Phlo sends its data there. | Depends on the system |

If you are not sure, choose ClickStack. It is the shortest to set up.

## Add ClickStack

In your project's folder:

```bash
uv add phlo-clickstack
uv run phlo services add clickstack
uv run phlo services start
```

Dagster and the Phlo API now send their data to it. You do not have to set anything else.

Load something, so that there is data to see:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

Then open `http://localhost:18080`. The first time, it asks you to create an account. Search for `dlt_events` to find the run you just made.

You can also query the logs with SQL. This counts the lines from each service:

```bash
uv run phlo clickstack query "SELECT ServiceName, count() FROM default.otel_logs GROUP BY 1"
```

## Add Grafana, Prometheus and Loki

```bash
uv add phlo-alloy phlo-loki phlo-prometheus phlo-grafana
uv run phlo services init --profile observability
uv run phlo services start --profile observability
```

A *profile* is a named group of services that Phlo leaves out unless you ask for it. Give the same `--profile observability` each time you run `services init` or `services start`.

Open Grafana at `http://localhost:3003` and sign in as `admin`. This shows the password that Phlo made for your project:

```bash
uv run phlo secrets get GRAFANA_ADMIN_PASSWORD
```

What each one does:

| Service | Address | What it does |
| --- | --- | --- |
| Grafana | `http://localhost:3003` | Shows charts and logs |
| Prometheus | `http://localhost:9090` | Stores measurements from Trino, MinIO and Phlo's own services, such as memory used |
| Loki | `http://localhost:3100` | Stores logs. It has no page of its own: read them in Grafana |
| Alloy | `http://localhost:12345` | Collects the logs and passes them to Loki |

If another program already uses one of these ports, [change it](../reference/configuration.md).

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
