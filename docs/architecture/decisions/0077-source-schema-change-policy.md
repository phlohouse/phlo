# ADR 0077: Per-source schema-change policy on DLT ingestion

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers

## Context

`@phlo.ingest.dlt` already had `schema_policy` (`strict`, `additive`, `drop_extra`), which the table store enforces when it writes. It rejects or keeps extra columns, but it cannot drop only the rows that carry them, it acts after DLT has extracted and staged the whole batch, and it speaks in table-store terms rather than in what a source owner wants to happen when upstream changes.

DLT has its own schema contracts (`schema_contract` on tables, columns and data types: `evolve`, `freeze`, `discard_value`, `discard_row`). Phlo does not use them. Each partition runs in a fresh DLT pipeline that has no memory of earlier loads, and DLT applies a contract only to a table it has already seen, so a contract set on a fresh pipeline is silently inert.

## Decision

1. **One argument, four values.** `on_schema_change` on the existing ingestion decorator takes `evolve`, `freeze`, `discard_columns` or `discard_rows`. No new decorator.
2. **Wrap DLT contracts.** Phlo copies the destination table's columns into the source's DLT schema, then sets the contract on each selected resource: `freeze` is `freeze`, `discard_columns` is `discard_value`, `discard_rows` is `discard_row`, applied to `columns` and `data_type`; `tables` stays `evolve`. `evolve` and an absent table keep DLT's default, so the first load defines the table.
3. **Two layers, one decision.** The value also fixes the table-store `schema_policy` (`evolve` to `additive`, `freeze` and `discard_rows` to `strict`, `discard_columns` to `drop_extra`), so DLT and the store cannot contradict each other. Combining it with a non-default `schema_policy` is a `PhloConfigError`.
4. **No behaviour change by default.** `on_schema_change` defaults to `None`, which leaves `schema_policy` alone and its default of `strict`. Making `evolve` the default would reverse the strict default chosen in the Iceberg schema-policy change, so it is opt-in.
5. **Reading the table.** An optional `TableSchemaObserver` capability (`observe_table_schema`) returns the table's Arrow schema on the write ref, or `None` when absent. Iceberg implements it. A store without it cannot enforce `freeze`, `discard_columns` or `discard_rows`, and Phlo raises before extracting rather than ignoring the choice.
6. **Failed contracts leave no residue.** A rejected package is dropped from the DLT pipeline, because DLT would otherwise retry it and ignore the next run's data. The error names the table and column and says nothing was written.
7. **Engines that cannot enforce it refuse it.** Sling and Airbyte manage target schemas themselves, so their decorators raise `PhloConfigError` if `on_schema_change` is given.

8. **Registry and migrations are untouched.** The schema registry stores snapshots and the schema-migration planner plans deliberate changes. Ingestion reads neither, so the policy and they cannot disagree: migrations make intended changes, `on_schema_change` decides what to do with unintended ones.

## Consequences

- A source owner states intent in one word, and a frozen source fails before any table change, not after staging.
- DLT reports the first violating column only, so a source with several new columns surfaces them one run at a time.
- Seeding column types from the table means a source whose inferred types differ from the table fails under `freeze` instead of creating a DLT variant column.
- Type changes remain explicit migrations under every value.
- Kafka keeps its own `schema_policy`.
