# ADR 0085: Plugins depend only on core; they reach each other through capabilities

## Status

Accepted (2026-12-05).

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names) and ADR 0056 (core layering).

## Context

ADR 0082 removed engine and service names from shared code. Two links remained. Core `phlo.telemetry` carried dlt, dbt, Trino, Iceberg and write-audit-publish helpers, so core still named five tools. And plugins imported each other: `phlo-core-plugins` and `phlo-openmetadata` built and inspected Pandera checks, `phlo-api` opened PostgreSQL operation controls and Dagster operations, `phlo-polaris` took a `PostgresResource` lock, `phlo-observe-plugin` subclassed a Dagster base class, and `phlo-dbt` borrowed the Pandera schema base.

## Decision

1. **Telemetry helpers live in their plugin.** `phlo.telemetry` offers `integration_helper()` (a fail-open lookup of a `phlo_observe` integration) and `null_scope()`. dlt, dbt, Trino, Iceberg and the Dagster WAP launcher each keep their own `telemetry` module.
2. **A plugin may import only `phlo.*`.** Another plugin's behaviour is reached through a capability family, resolved with `phlo.application.discovery.require_capability()`, which discovers plugins once and fails closed with an install hint.
3. **New and filled-in families:**
   - `quality_backend` (previously reserved): `create_check(kind, **params)` and `describe_check(check)` with a neutral `QualityCheckDescription`. Pandera provides it; quality plugins, API audits and OpenMetadata sync use it.
   - `coordination_lock`: `lock(key)`; PostgreSQL provides advisory locks for Polaris releases.
   - `operation_control_store`: `open(db_url, namespace)`; PostgreSQL provides the shared operation controls the API uses. `RATE_BUCKET_CAP` and `OperationExclusionConflict` moved to `phlo.operations.journal`.
   - `orchestrator_launcher`: launch, retry, terminate, backfill and partitions; Dagster provides it for the API.
   - `phlo.plugins.OrchestratorExtensionPlugin` is the core base class for orchestrator extensions; `DagsterExtensionPlugin` extends it.
4. **Enforced by import-linter.** Contracts "Plugins never import each other" and "Core never imports a plugin package" run in `make check`. `phlo-testing` is the test harness and is exempt.
5. **Install-time links.** `phlo-polaris` and `phlo-observe-plugin` no longer hard-depend on `phlo-postgres` and `phlo-dagster`; those are the `postgres` and `dagster` extras. `phlo-api` keeps `phlo-pandera` and `phlo-postgres` as bundled default providers (the durable settings store needs PostgreSQL), but no longer imports either.

## Consequences

- Another quality backend, lock provider, control store or orchestrator works wherever these consumers run, by registering the capability.
- With no provider installed, the feature fails with a message naming the capability and what to install; there is no silent fallback.
- Defaults do not move: the default stack resolves the same providers as before.
