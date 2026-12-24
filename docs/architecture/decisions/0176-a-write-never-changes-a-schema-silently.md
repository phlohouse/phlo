# ADR 0176: A write never changes the columns of a table silently, and history can be loaded twice

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2026
- Evidence: issues [#1065](https://github.com/phlohouse/phlo/issues/1065) and [#1066](https://github.com/phlohouse/phlo/issues/1066); [#1075](https://github.com/phlohouse/phlo/pull/1075) and [#1077](https://github.com/phlohouse/phlo/pull/1077) (2026-10-08); [#1137](https://github.com/phlohouse/phlo/pull/1137) (2026-10-19)
- Decision owner: Phlo project maintainers

## Context

A load could bring columns that the table did not have. A merge then dropped them and stored the rest, and only a warning in the log said so.

Some sources publish numbered versions that must all be kept, such as corrected documents. Appending them stores a version twice when a load is repeated. Merging them loses the older ones.

## Decision

1. **The table store checks the columns before it writes anything.** `schema_policy` says what may happen.
2. **The default is `strict`**: a column too many is an error.
3. **`additive` adds new columns** that may be empty, in the same commit as the rows. **`drop_extra` leaves them out**, because the project asked for it.
4. **An existing column is never changed by a load.** That takes a migration.
5. **`merge_strategy="history"` keeps every version.** A version that is there already is skipped. The same version with other contents is refused, and nothing of that load is stored.
6. **A table with rows in it becomes a history table only after a check** of all its rows.

## Consequences

- A source that adds a column stops the load until someone decides. The option `on_schema_change` lets a load decide beforehand ([ADR 0077](0077-source-schema-change-policy.md)).
- A history load can be repeated as often as needed.
- The versions of one load have to fit in memory.
- The promise holds while only history loads write to the table.

## Alternatives considered

- **Drop the columns and warn.** The old behaviour, rejected in #1065. It is still possible with `drop_extra`, when a project asks for it.

## Related

- [Evolve a schema](../../guides/evolve-a-schema.md) and [ADR 0132](0132-change-tracking-merge-policy.md)
