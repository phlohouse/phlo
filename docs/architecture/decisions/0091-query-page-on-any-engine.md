# ADR 0091: The Query page runs on the selected query engine

## Status

Accepted (2026-12-08). Amended by [ADR 0158](0158-change-data-and-access-with-sql.md): SQL that changes tables takes a path of its own.

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names), ADR 0088 (read-only query per engine) and ADR 0089 (DuckLake and DuckDB local stack).

## Context

ADR 0088 moved notebook SQL onto the selected engine's `read_only_query` path, but the Query page, its catalog browser, saved queries and the readiness check still called the Trino preview coordinator directly. A project on `phlo init --stack ducklake` has no Trino, so its Query page said "Query setup" and could not run anything.

## Decision

1. **One path for every engine.** The Query page resolves the selected engine with `resolve_read_only_query()` and uses its `scope`, `validate` and `run` for queries, saved queries, data previews and the readiness probe. There is no engine name in the shared code and no fallback to another engine.
2. **Optional capabilities, declared by the engine.** Beyond running queries, an engine may implement:
   - `ReadOnlyCatalog`: `catalog_relations(scope)` returns SQL for its schemas, tables and columns with fixed column names, which the shared layer filters, orders and pages as subqueries; `describe_table` adds the definition, comments, row count and snapshot it knows.
   - `ReadOnlyExplain`: shows a validated query's plan.
   - `ReadOnlyQueryPreflight`: local setup checks to report before probing (Trino's preview TLS, credentials and catalog map).
   `/query/engines` reports `can_browse` and `can_explain`, and the UI hides what the engine does not offer. Queries run either way.
3. **Implementations.** Trino keeps its preview coordinator behaviour, including the rebuilt definition when a read-only identity may not see `SHOW CREATE`. DuckDB lists the attached table store from `information_schema`, describes tables with `duckdb_tables()`, `duckdb_views()` and `duckdb_columns()`, and explains on the same locked, read-only, file-less connection. ClickHouse runs queries but does not list its catalog yet.
4. **The generated stack asserts one API process for the Query page** whenever it includes phlo-api with one worker, not only when `trino-preview` is installed, and local development sign-in gets Query page rights with phlo-api.

## Consequences

- The Query page works out of the box on both `phlo init` stacks.
- Query evidence records the engine that ran the query.
- Trino role tables in `information_schema` are hidden from the browser instead of probed.
- Exact row counts of an asset remain a Trino/Iceberg feature.

## Alternatives considered

- **Engine-supplied async listing methods.** Rejected: four methods per engine, each with its own paging and quoting. SQL relations keep paging, filtering and name quoting in one shared place.
- **A generic `information_schema` reader for every engine.** Rejected: catalogs, system schemas and comment columns differ by engine, so each engine says what belongs to its scope.
