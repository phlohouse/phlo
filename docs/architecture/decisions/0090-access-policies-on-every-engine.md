# ADR 0090: Access policies on every engine that can enforce them

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers
- Builds on ADR 0084 (engine-agnostic column masks and row filters), ADR 0088 (read-only query per engine) and ADR 0089 (DuckLake and DuckDB local stack).

## Context

ADR 0084 added `access_policies` with one enforcer, Trino. The DuckLake stack queries with DuckDB, which declared nothing, so a project on that stack could not mask a column at all. The shared check also accepted any installed enforcer: with Trino installed next to a selected DuckDB, `phlo services init` passed while notebooks read the tables raw. DuckDB runs in-process and has no users, so Trino's per-user model does not carry over. Separately, DuckDB's read-only path let a two-part name reach other attached databases, including the DuckLake catalogue, which holds inlined rows and column bounds.

## Decision

1. **The selected engine must enforce.** `check_access_policies` resolves the selected `query_engine` the way capability resolution does (environment override, `capabilities.defaults`, the only installed engine, the family default) and requires an `access_policy_enforcer` of the same name. Only that enforcer validates the masks, since they are written in its dialect.
2. **DuckDB enforces on its shared read paths, for everyone.** `phlo-duckdb` declares the capability. Notebook SQL cells, asset previews and the engine's `preview` rewrite each query: every reference to a protected table, by any spelling or through a lake view that reads it, becomes a subquery that filters the raw rows and shows each mask instead of its column. As on Trino's preview server, every entry applies to everyone there. Pipelines, quality checks and `phlo duckdb query` read raw tables, as Trino's pipeline identities do.
3. **Fail closed on names.** Name resolution follows DuckDB (a view binds in its own schema, then `main`; a two-part name may be catalog.table). A two-part name whose first part is not a lake schema (or `information_schema`, `pg_catalog`) is refused, policies or not: `duckdb_databases()` hides the DuckLake catalogue, so a deny list would miss it. With policies, table functions and a CTE named like a protected table are refused, and a view that renames its columns cannot be read.
4. **Previews that run as the API declare themselves.** Observatory's table-preview endpoint reads as the API's own identity. An engine whose `preview` applies the policies sets `previews_apply_access_policies`; for any other engine the endpoint refuses a protected table and points to the asset page or a notebook.

## Consequences

- An engine with users (Trino) keeps per-user rules; an engine without them (DuckDB) protects what Phlo serves to people. The reference says which applies.
- DuckDB has no server boundary: whoever can open the lake's files reads raw data, as with object storage on the default stack.
- DuckDB reads `phlo.yaml` in-process, so a changed policy applies once the API restarts.
- ClickHouse holds published copies under its own names, not lake tables, so it declares nothing; selecting it as the query engine with `access_policies` set fails the shared check.
