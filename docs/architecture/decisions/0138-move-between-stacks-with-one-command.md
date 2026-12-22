# ADR 0138: One command moves a project between stacks

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- Points 1 and 3 are replaced by [ADR 0140](0140-puddle-pond-and-lake.md), which also names the stacks: the local stack is a puddle, the lakehouse stack a lake.
- Applies to `phlo migrate stack`, `phlo.operations.stack_move`, `phlo.operations.table_comparison`, `phlo.operations.stack_checks` and `TransformationProviderPlugin.get_view_builder`.

## Context

A project starts on the local stack and later needs the lakehouse stack, or goes back. The parts exist: `phlo migrate tables` copies tables and [ADR 0137](0137-carry-load-history-between-stacks.md) carries the record of loaded days. Doing it by hand takes nine steps in the right order, and a forgotten one is found late: views are missing, loaded days load twice, or a policy fails on the first run.

## Decision

1. **A move goes between named stacks.** `phlo migrate stack <name>` takes the names `phlo init --stack` knows. A stack states its extras, its providers and the SQL dialect of its engine, and the command contains no engine names. A project that selects a provider outside its stack is refused, because the command cannot tell what it runs on.
2. **The old data is only read.** This is what makes going back cheap and certain.
3. **Both stacks' packages are installed while copying.** The copy runs once, in the orchestrator's container, which reaches every table store. The stores are started, the schedules are not, so nothing loads during a copy.
4. **Values are compared, not only rows.** Each table is read back from the new store. For each column the number of empty values, the lowest, the highest and the total must match. A difference fails the move.
5. **What can be known early is checked early.** SQL is checked before anything changes, and ingestion policies as soon as the new packages are installed. SQL that is certain to differ stops the move; SQL whose meaning depends on column types is only listed, because the text does not say them.
6. **A failure puts the project back.** `phlo.yaml`, `pyproject.toml` and `uv.lock` are kept before the first change and restored, the packages follow the lock file, and the services start again if they ran. This is why uv has to manage the packages.
7. **Undo is refused once the new stack has loaded something.** The two stores then differ, and returning would lose rows without saying so. Going back is then another move, which takes the rows along.
8. **Views are created by the provider that owns them.** A transformation provider may implement `get_view_builder()`. Views do not move between table stores, and an incremental model that reads one fails until it exists. A view that cannot be created is reported and does not fail the move, because the tables are complete without it.

## Consequences

- A new stack takes part by filling in its entry, and a new table store by supporting the existing table transfer.
- The project's services stop for as long as the copy takes, and the lake is stored twice until the old copy is removed.
- A project without uv follows the manual steps in the guide.

## Alternatives considered

- **Copy while the old stack keeps running.** Rejected: rows loaded meanwhile would be missing without a sign.
- **Compare a hash of every row.** Rejected: stores differ in the precision of times and the spelling of numbers, so equal rows would be reported as different.
- **Merge the new rows back on undo.** Rejected: it hides a second migration behind a command that promises none.
