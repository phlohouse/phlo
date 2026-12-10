# ADR 0112: A native semantic layer

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0091](0091-query-page-on-any-engine.md) (the read-only query path every engine offers) and the capability model of [ADR 0033](0033-hook-based-capability-plugins.md), whose unused `SemanticLayerProvider` sketch this replaces.

## Context

A metric such as revenue was defined again wherever it was used: in a dashboard, in a notebook, in an API client. Definitions drifted, and none of them knew about phlo's access policies. Phlo needed metrics and dimensions defined once and served the same way to BI tools, Observatory notebooks and the Query page, and the phlo API, on every query engine a project can run, without a fresh project needing new services or settings.

Three ways were considered:

- **Cube.** A separate Node service (plus Cube Store for pre-aggregations) with its own engine connections and credentials and its own access model. Its SQL API gives BI tools a Postgres-compatible endpoint. It would add a service, a secret and a second place where access is decided, and its connections bypass phlo's masking.
- **MetricFlow.** Apache-2.0 since October 2025, but a compiler only: it needs a dbt project and a dbt adapter (no ClickHouse), and the serving APIs (JDBC, GraphQL) belong to dbt Cloud. Phlo projects do not have to use dbt.
- **Native definitions compiled by phlo.** No new service. The compiler targets the dialect each engine already declares, and queries run through the engine's existing read-only path.

## Decision

1. **Definitions live in `semantic/*.yml`, in dbt's shape.** Semantic models (a relation, its entities, dimensions and measures) and metrics (simple, ratio, derived) are written as dbt writes them, so they read the same to dbt users and could move to MetricFlow or the Open Semantic Interchange later. A model names its relation with `table:` rather than `ref()`. A project without the folder has no semantic layer; nothing else changes.
2. **One compiler, every engine.** `phlo.semantic` builds each query in sqlglot's portable SQL and transpiles it to the `sql_dialect` that the engine's read-only path declares. Core names no engine. Each model that supplies a requested metric is aggregated on its own, with many-to-one joins only (a foreign entity joins the model whose primary entity has its name), so rows never fan out. Metrics from several models are joined on the requested dimensions through the union of their keys. Nulls sort last everywhere.
3. **Queries go through the read-only path.** The API (`/api/v1/semantic`, `/semantic/compile`, `/semantic/query`), the CLI (`phlo semantic query`) and semantic SQL all call the engine's `validate` and `run`, so access policies, masking, budgets and the query audit apply unchanged. Querying needs the same permission as the Query page (`dataset.query`).
4. **Semantic SQL.** `SELECT <metrics and dimensions> FROM semantic.metrics [WHERE …] [HAVING …] [ORDER BY …] [LIMIT …]` is rewritten before validation in the Query page and notebook SQL cells. Other SQL is left alone, and so is a project without a semantic layer, so a real schema named `semantic` still reads normally.
5. **Filters are a small grammar.** Query filters may compare dimensions with values (comparisons, `IN`, `BETWEEN`, `LIKE`, `IS NULL`, boolean logic, casts, dates and intervals) and nothing else. Functions, subqueries and table references are refused before any SQL is built. Definition expressions are project code and are not restricted.
6. **BI tools plug in as `semantic_sink` capabilities.** `phlo semantic publish` hands the layer to every installed sink. `build_dataset` flattens a model into a SELECT that exposes every reachable dimension and each measure's input, plus metric expressions over those columns, in the tool's dialect. phlo-superset publishes one virtual dataset per model, with saved metrics, on the database pointing at the query engine, writing SQL in that database backend's dialect. It also publishes on `phlo services start`. It marks what it publishes and never changes or removes a dataset it did not publish.
7. **Observatory.** The Metrics page shows the semantic layer by default when the project has one: metrics, models, and an explorer that runs metrics by dimensions and grains through the API and opens the same question as semantic SQL. The earlier draft metric definitions remain under Drafts.

## Consequences

- A fresh project gets the semantic layer with no service, setting or credential: add a folder.
- Metrics that need measures from more than one model cannot be a single BI dataset metric; the publish report lists them as skipped, and the other surfaces still compute them.
- Cumulative and conversion metrics, pre-aggregation and caching are not provided. Pre-aggregation can be added as materialised tables later without changing definitions.
- BI tools that query the engine directly (Superset) apply the engine's own access control, not phlo's API checks; masking and row filters enforced in the engine still apply.

## Alternatives considered

See Context. A Postgres wire endpoint for BI tools was also considered and rejected for now: it would be a second query surface with its own authentication, while publishing datasets reuses the BI tool's existing connection to the engine.
