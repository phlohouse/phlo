# ADR 0181: Tables move between stores through one contract

## Status

Accepted (back-filled 2026-12-24).

- Original decision: December 2026
- Evidence: [#1407](https://github.com/phlohouse/phlo/pull/1407) (2026-12-07)
- Decision owner: Phlo project maintainers

## Context

A project that starts with DuckLake and moves to Iceberg would have to load everything again. Some sources no longer have their old data. A program for each pair of stores would not scale with the number of stores.

## Decision

1. **A table store can hand over and take in tables**, with the contract `TableTransferStore`: list the tables, count the rows, export and import.
2. **`phlo migrate tables` knows no store by name.** It asks for the two stores that the project names.
3. **It copies the current rows, the types and the partitions**, from one snapshot, and compares the number of rows on both sides.
4. **The source is never changed.** A target that has rows is refused, unless `--replace` is given.
5. **The history of a table does not move.**

## Consequences

- A new store that follows the contract can exchange tables with all others.
- Reading a table as it was before the move is only possible in the old store.
- The record of what is loaded moves separately ([ADR 0137](0137-carry-load-history-between-stacks.md)), and one command does both ([ADR 0138](0138-move-between-stacks-with-one-command.md)).

## Alternatives considered

- **Load everything again.** Always possible if the source still has the data.

## Related

- [Move between stacks](../../guides/move-between-stacks.md)
