# ADR 0081: Opt-in PII pseudonymisation at ingest

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers

## Context

Personal data in a source usually has no business in the lakehouse in the clear, but Phlo is a framework and does not decide what a project treats as personal. Masking at query time (Trino views) leaves the raw value in Iceberg and in the MinIO staging area, where any reader of the bucket sees it.

## Decision

1. **One argument on the existing decorator.** `pii` maps a column to `hash`, `drop` or `redact`. It is an argument of the ingestion decorators, not a new decorator. Omitted (the default), nothing changes for the asset, its metadata or its table.
2. **Policies are engine-agnostic and live in shared code.** `pii` and `on_schema_change` are implemented once in `phlo.ingest_policies` (validation, key handling, the row/Arrow transforms, the Arrow schema-change check, the schema-policy mapping), not in an engine package.
3. **Engines declare capabilities; shared code decides.** Each ingestion provider plugin declares `ingestion_support` (`phlo.capabilities.IngestionSupport.policy_application`): `in_flight` (Phlo code runs on rows while the engine extracts them), `staged` (the engine writes a private staging location that Phlo reads as Arrow, transforms, commits and deletes) or `none` (the engine writes straight to the destination; the default). A decorator passes its declaration to `resolve_ingest_policies`, which accepts the policies a declaration allows and refuses the rest with an error built from the declaration and the installed engines that can. No decorator hard-codes a refusal.
4. **Engines today.** phlo-dlt is `in_flight`: `pii` is a DLT map step on every selected resource, and `on_schema_change` keeps its DLT schema-contract enforcement (ADR 0077). phlo-sling is `staged`: with a policy set, Sling runs `full-refresh` into a private temporary parquet file (never to its configured target), Phlo reads it as Arrow, applies `pii` then `on_schema_change`, commits to the table store (merge on a single `primary_key`, append without one, overwrite for `mode="full-refresh"`) and removes the staged files whether or not the commit succeeds. phlo-airbyte is `none`: Phlo only triggers and observes a sync and never mutates the connection, whose destination connector writes rows without passing through Phlo, so it cannot honour a row policy and is refused from its declaration.
5. **Order.** `pii` runs before the schema comparison, so a column it drops or retypes is judged as stored. In DLT the map step precedes the contract.
6. **Keyed hashing.** `hash` is HMAC-SHA256 as hex. A plain hash of an email or phone number can be reversed by guessing; the key makes that infeasible while keeping equal inputs equal, so the column still joins. There is no per-column salt, so a value joins across columns and tables of the project. Nulls (None, NaN, pandas NA) stay null for every action.
7. **Generated per-project key.** `PHLO_PII_HASH_KEY` is declared as a generated secret by the Dagster service, so `phlo services init` creates it (256 bits, hex) and `phlo services start` creates it for projects that predate it, like every other generated credential. It lives in the project's secrets store, encrypted or not, and reaches the code location as the mounted project secrets. It has no default.
8. **Fail closed.** A missing, unreadable or short (under 32 characters) key raises `PhloConfigError` before the source is read, naming `phlo services start` and `phlo secrets set`. There is no unkeyed fallback.
9. **Declared and recorded.** Policy mistakes (unknown action, dropping the `unique_key` or a column the schema still declares, including a pyiceberg or Arrow `table_schema`) fail at decoration. The asset records the policy in `pii` metadata, never the key.
10. **Table-store contracts.** Staging engines need two optional table-store capabilities: `TableSchemaObserver` (read the destination's columns) and `ArrowSchemaTableStore` (derive a table schema from Arrow). Iceberg implements both.

## Consequences

- Losing or replacing the key breaks joins between old and new rows; rotating a key means re-ingesting. The key must be backed up with the project's secrets.
- Pseudonymised data is still personal data under most privacy regimes; this reduces exposure and is not anonymisation.
- Hashing is exact-match: normalisation (case, whitespace) is the source function's job.
- Only top-level columns are covered; nested structures need flattening or dropping in the source.
- A staged Sling load runs Sling as a full refresh into private files, so Sling's own bookmark (kept in its target) does not exist. For `mode="incremental"` Phlo resumes from the destination instead: it reads the largest committed `update_key` through the optional `ColumnBoundTableStore` capability and adds it to the source `where` (inclusive when merging on a key, exclusive when appending). The first load reads everything. The bookmark is skipped, with a logged event, when the table store cannot report it or when `pii` rewrites the `update_key` column.
- A new ingestion engine gets both policies by declaring `staged` or `in_flight` and applying the shared helpers, with no change to the decorators of other engines.
- Existing rows already in a table are not rewritten when `pii` is turned on later.
