# ADR 0095: Notebook SQL cells pick their query engine

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers
- Builds on ADR 0088 (read-only query per engine).

## Context

A stack can have more than one query engine installed, for example Trino over the lakehouse and ClickHouse serving published marts. Notebook SQL cells always ran on `capabilities.defaults.query_engine`, so a notebook could not read both. ClickHouse's read-only path was also unusable from a fresh stack: nothing handed the API container ClickHouse's credentials.

## Decision

1. **A cell names its engine.** A lakehouse SQL cell may store `query_engine` in its `metadata.phlo`. It runs through `resolve_read_only_query(name)`; an engine that is not installed fails with the resolver's message and never falls back to another. A cell without one follows the selected engine, so older notebooks run unchanged. The Observatory lists every installed `read_only_query` engine for the cell to pick.
2. **Schedules cover the choice.** A schedule's signature covers each cell's engine. The field is added to the signed digest only when set, so existing signatures stay valid.
3. **Promotion stays on the dbt engine.** dbt runs on the selected engine, so only cells on that engine can be promoted to a model.
4. **Services hand clients their settings.** A service manifest may declare `client_settings.<kind>` (environment and `secret_env` variables) and another may declare `client_of: [<kind>]`. Every enabled provider's settings are merged into each client, without a `depends_on`. Unlike a role, many services can serve one kind. phlo-api is a `query_engine` client; phlo-clickhouse hands it `CLICKHOUSE_PASSWORD`, user and database. The API never names an engine.

## Consequences

- Adding ClickHouse to a stack (`phlo services add clickhouse`) is enough for notebook cells to read it; the phlo-api image gets the engine's extra from the installed engines (PR #1414).
- Another engine that needs credentials in the API declares its own `client_settings.query_engine`.
- The catalog browser in notebooks still reads the selected engine.
