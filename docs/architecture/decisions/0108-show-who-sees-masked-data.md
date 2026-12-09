# ADR 0108: Show who sees masked data, from capabilities

## Status

Accepted (2026-12-09).

- Decision owner: Phlo project maintainers
- Builds on ADR 0084 (engine-agnostic column masks and row filters) and ADR 0090 (access policies on every engine that can enforce them).

## Context

`access_policies` say which users get which column masks and row filter, but
what a person actually sees depends on where they read: Trino restricts only
the listed users, Trino's preview server and DuckDB run as service identities
and restrict everyone, and DuckDB's pipelines and an engine that holds published
copies (ClickHouse) read raw. Nothing showed this, so checking who could see a
column meant reading `phlo.yaml` and knowing each engine's model. Observatory
must not name an engine to explain it.

## Decision

1. **Enforcers declare their surfaces.** `AccessPolicyEnforcerSpec` gains
   `surfaces`, a tuple of `AccessPolicySurface(name, description, applies_to)`.
   `applies_to` is `listed_users` (the entry's `users`, or everyone but
   `except_users`), `everyone` (the surface runs as a service identity) or
   `nobody` (the engine serves raw data there, declared so the gap is visible).
   An enforcer that declares none is shown as one surface, named after it, that
   applies the policies to the listed users. `phlo-trino` declares `trino`
   (listed users) and `trino-preview` (everyone); `phlo-duckdb` declares
   `duckdb` (everyone) and `duckdb-pipelines` (nobody).
2. **One shared description.** `phlo.application.access_policies.describe_table_access`
   builds the view for a table from the policy model and the capability
   registry: the matching entry, every enforcer with its surfaces and whether it
   is the selected query engine, and the installed query engines that declare no
   enforcer. It never raises for a bad configuration; it reports `invalid` or
   `unenforced` with the shared check's own message.
3. **`GET /api/v1/tables/{table_name}/access`** returns that view
   (`asset.read`), and Observatory's asset page gets an **Access** tab: each
   column with the value restricted readers see, the row filter, the restricted
   or unrestricted users, where each engine applies the masks, engines that do
   not, and a check of what a named user sees on every surface.

## Consequences

- A new engine shows up in the view by declaring the capability and its surfaces; Observatory and phlo-api need no change.
- The user check compares names exactly, as the engines do. It cannot know who an identity really is: without authentication a user name is only a claim (ADR 0084).
- The view reads `phlo.yaml` as phlo-api loaded it, the same configuration the engines were rendered from at `phlo services init`.
