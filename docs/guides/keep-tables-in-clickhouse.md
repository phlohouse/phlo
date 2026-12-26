# Keep tables in ClickHouse

ClickHouse is a database that answers questions about very large tables quickly. This guide shows how to make it both the place where a project keeps its tables and the engine that queries them. Loads, models, checks and exports then work as before.

Choose this if you already use ClickHouse, or if your dashboards have to be fast over a lot of rows. If you only want to send finished tables to a ClickHouse that other people read, [export to it](export-files.md) instead.

## What you give up

ClickHouse keeps no old versions of a table. So you cannot go back to an earlier version, use [write, audit, publish](../concepts/write-audit-publish.md) or [try changes on a copy](try-a-model-change.md). If you need any of these, keep the kind of tables that your stack started with.

Tables that you already have are not moved to ClickHouse, so it is easiest to do this in a new project, or before you have loaded much.

## 1. Add ClickHouse

```bash
uv add phlo-clickhouse
uv run phlo services add clickhouse
uv run phlo clickhouse status
```

These commands start ClickHouse in a container, so you need Docker, even on a puddle.

To use a ClickHouse that you already have, run only the first command. Then give its details in `phlo.yaml`, and store its password with `uv run phlo secrets set CLICKHOUSE_PASSWORD`:

```yaml
env:
  CLICKHOUSE_HOST: clickhouse.example.com
  CLICKHOUSE_HTTP_PORT: 8443
  CLICKHOUSE_SECURE: "true"
  CLICKHOUSE_USER: phlo
```

## 2. Make it the project's store

In `phlo.yaml`, set `clickhouse` for both jobs, and remove the `catalog` line if there is one:

```yaml
capabilities:
  defaults:
    table_store: clickhouse
    query_engine: clickhouse
```

If the project has services, set them up again and start them:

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

`phlo query` can only read. To run any other kind of statement, or one that only ClickHouse understands, use a ClickHouse command. For a ClickHouse that you run yourself, use `clickhouse-client`. For one that Phlo started in a container, use the Phlo command:

```bash
uv run phlo clickhouse query "SHOW DATABASES"
uv run phlo clickhouse query \
  --file report.sql --format CSV
```

## 4. Build models

Phlo Transform needs no further settings. For dbt, add its ClickHouse adapter:

```bash
uv add "phlo-clickhouse[dbt]"
```

## Related

- [ClickHouse Ops](../../examples/lakehouses/clickhouse-ops/README.md), an example project that keeps everything in ClickHouse
- [Settings and ports](../../packages/phlo-clickhouse/README.md)
- [Choose your stack](choose-your-stack.md), for the other places to keep tables
