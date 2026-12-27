# ADR 0200: Exports reach the project's own database by name

## Status

Accepted (2026-12-27)

- Decision owner: Phlo project maintainers
- Builds on [ADR 0119](0119-deliver-exports-to-named-destinations.md) and [ADR 0165](0165-finished-tables-in-postgres-with-generated-apis.md).
- Applies to `exports.tables`, `deliver_to`, `ServingTarget`, phlo-postgres and phlo-postgrest.

## Context

PostgREST and Hasura serve the schema `marts` of the project's PostgreSQL. The only documented way to fill it was a Python function in phlo-trino, so a puddle or a pond could run PostgREST but had nothing to serve.

An export to a `postgresql://` destination already worked with every query engine. But its address differs between a container and the user's own computer, its password had to be repeated in `phlo.yaml`, and its record of deliveries landed among the served tables, where anyone could read it.

## Decision

1. **A publish target may be an export destination.** One that implements `ServingTarget.export_target(name)` can be named in `to` and `deliver_to` without an entry in `phlo.yaml`. It returns the address, password and schema that work from where the export runs. Core knows no database by name.
2. **An entry with the same name wins**, so a project can still point the name elsewhere.
3. **The export stays an export.** The table is read through the selected query engine with its access policies, a write-audit-publish run holds the copy back until it is published, and the files stay in `.phlo/exports`.
4. **In the project's own database, Phlo keeps its record of deliveries in the schema `phlo`**, using the new setting `ledger_schema`.
5. **PostgREST follows the tables.** An event trigger in PostgreSQL tells it about new, changed and dropped tables, whoever makes them.

## Consequences

- Choosing tables for an API takes the same few lines on every stack.
- The whole table is in memory during the copy. `publish_marts_to_postgres` still copies in batches, and it is still there for large tables on a lake.
- Only a superuser can make an event trigger. With another database user, `phlo postgrest reload-schema` is still needed.

## Alternatives considered

- **A copy of `publish_marts_to_postgres` for DuckDB.** Rejected: it would need one function for each engine, and Python code for what is only a list of tables.
- **A new `publish:` block.** Rejected: it would repeat `table`, `columns`, `cron` and the rules of `exports.tables`.
