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

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

- **The contract is a Python class.** The code that loads the rows, the types of the table and the documentation can all use it. In Great Expectations the rules were in a JSON file, with a checkpoint and a configuration file beside it, all apart from the code.
- **It checks a data frame in memory**, so a load can be stopped before its rows are stored. That is the moment at which Phlo needs an answer.
- **There is little to set up.** A project needs one class, and no folder of its own for checks.
- **An editor and a type checker understand it**, and a change to a rule is a normal change to code.

What speaks against it: Great Expectations can check a table inside the database, and makes readable reports. Pandera has to load the rows into memory. For tables that exist, dbt tests and `@phlo.quality.pandera` do that work, and Observatory shows the results.

## Consequences

- One class is both the documentation of a source and the check on it.
- A single bad row stops the whole load. Since December 2026 a load can choose to keep the good rows and store the bad ones apart, with `rejected_rows` ([#1683](https://github.com/phlohouse/phlo/pull/1683)).
- Pandera is one provider of checks. Others can be added under `phlo.quality` ([ADR 0167](0167-one-decorator-family-for-each-stage.md)).

## Alternatives considered

- **Great Expectations.** Used for two days and replaced. See the reasons above.
- **Only dbt tests.** They run after the rows are stored, which is too late to keep bad rows out.

## Related

- [Data quality](../../concepts/data-quality.md)
