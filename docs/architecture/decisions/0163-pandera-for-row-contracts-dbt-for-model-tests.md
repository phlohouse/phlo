# ADR 0163: Pandera checks rows as they arrive, dbt tests check models

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2025
- Evidence: [`943f40e9`](https://github.com/phlohouse/phlo/commit/943f40e946b6b3815f688add521178e3873296b5) (2025-10-10, Great Expectations added); [#4](https://github.com/phlohouse/phlo/pull/4) (2025-10-12, moved to Pandera); [#19](https://github.com/phlohouse/phlo/pull/19) (2025-11-06, more schemas)
- Decision owner: Phlo project maintainers

## Context

The project started with Great Expectations and replaced it with Pandera two days later. #4 describes what moved: reusable schemas and an asset check that stops the run and records what it found. **It does not say what was wrong with Great Expectations.**

## Decision

1. **A Pandera schema is the contract of a load.** It is a Python class with the columns, their types and the values that are allowed. `validation_schema` names it, and the same class decides the types of the table.
2. **Rows are checked before they reach the table.** If they do not fit, the load fails.
3. **dbt tests check the models** that are built from those tables, because they are written next to the model in the same language.
4. **`@phlo.quality.pandera` checks a table that exists**, for rules that belong to neither.
5. **All three report in the same way**, as checks of the asset, with one rule for what stops a run ([ADR 0003](0003-quality-severity-policy.md)).

## Consequences

- One class is both the documentation of a source and the check on it.
- A single bad row stops the whole load. Since December 2026 a load can choose to keep the good rows and store the bad ones apart, with `rejected_rows` ([#1683](https://github.com/phlohouse/phlo/pull/1683)).
- Pandera is one provider of checks. Others can be added under `phlo.quality` ([ADR 0167](0167-one-decorator-family-for-each-stage.md)).

## Alternatives considered

- **Great Expectations.** Used for two days and replaced. No reason is recorded.
- **Only dbt tests.** They run after the rows are stored, which is too late to keep bad rows out.

## Related

- [Data quality](../../concepts/data-quality.md)
