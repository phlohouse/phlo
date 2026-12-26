# Keep tables in ClickHouse

ClickHouse is a database that answers questions about very large tables quickly. This guide makes it the place where a project keeps its tables, and the engine that queries them. Loads, models, checks and exports then work as before.

Choose this if you already use ClickHouse, or if dashboards have to be fast on a lot of rows. If you only want to send finished tables to a ClickHouse that others read, [export to it](export-files.md) instead.

## What you give up

ClickHouse keeps no old versions of a table. So there is no going back to an earlier version, no [write, audit, publish](../concepts/write-audit-publish.md), and no [trying of changes on a copy](try-a-model-change.md). If you need one of these, stay with the tables that your stack started with.

Tables that you already have are not moved. It is easiest to do this in a new project, or before you load much.

## 1. Add ClickHouse

```bash
uv add phlo-clickhouse
uv run phlo services add clickhouse
uv run phlo clickhouse status
```

This starts ClickHouse in a container, so it needs Docker, also on a puddle.

To use one that you already run, leave out the second command. Name it in `phlo.yaml` instead, and store its password with `uv run phlo secrets set CLICKHOUSE_PASSWORD`:

```yaml
env:
  CLICKHOUSE_HOST: clickhouse.example.com
  CLICKHOUSE_HTTP_PORT: 8443
  CLICKHOUSE_SECURE: "true"
  CLICKHOUSE_USER: phlo
```

## 2. Make it the project's store

In `phlo.yaml`, name it for both jobs, and take out the `catalog` line if there is one:

```yaml
capabilities:
  defaults:
    table_store: clickhouse
    query_engine: clickhouse
```

If the project has services, make them again:

```bash
uv run phlo services init
uv run phlo services start
```

## 3. Load and look

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo query "SELECT * FROM raw.events LIMIT 5"
```

Loading the same day again updates its rows and adds none, as everywhere in Phlo.

`phlo query` only reads. To run another statement, or one that ClickHouse alone knows, use its own command:

```bash
uv run phlo clickhouse query "SHOW DATABASES"
uv run phlo clickhouse query \
  --file report.sql --format CSV
```

## 4. Build models

Phlo Transform needs no more settings. dbt needs its ClickHouse adapter:

```bash
uv add "phlo-clickhouse[dbt]"
```

## Related

- [ClickHouse Ops](../../examples/lakehouses/clickhouse-ops/README.md), an example project that keeps everything in ClickHouse
- [Settings and ports](../../packages/phlo-clickhouse/README.md)
- [Choose your stack](choose-your-stack.md) for the other places to keep tables
