# ADR 0081: Opt-in PII pseudonymisation at ingest

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers

## Context

Personal data in a source usually has no business in the lakehouse in the clear, but Phlo is a framework and does not decide what a project treats as personal. Masking at query time (Trino views) leaves the raw value in Iceberg and in the MinIO staging area, where any reader of the bucket sees it.

## Decision

1. **One argument on the existing decorator.** `pii` on `@phlo.ingest.dlt` maps a column to `hash`, `drop` or `redact`. No new decorator. Omitted (the default), nothing changes for the asset, its metadata or its table.
2. **Before staging.** The transform is a DLT map step on each selected resource, so raw values never reach the staging parquet or Iceberg. Dict rows, pandas and Arrow items are handled; other items fail rather than pass through unchanged.
3. **Keyed hashing.** `hash` is HMAC-SHA256 as hex. A plain hash of an email or a phone number can be reversed by guessing; the key makes that infeasible while keeping equal inputs equal, so the column still joins. There is no per-column salt, so a value joins across columns and tables of the project.
4. **Generated per-project key.** `PHLO_PII_HASH_KEY` is declared as a generated secret by the Dagster service, so `phlo services init` creates it (256 bits, hex) and `phlo services start` creates it for projects that predate it, like every other generated credential. It lives in the project's secrets store, encrypted or not, and reaches the code location as the mounted project secrets. It has no default.
5. **Fail closed.** A missing, unreadable or short (under 32 characters) key raises `PhloConfigError` before the source is read, naming `phlo services start` and `phlo secrets set`. There is no unkeyed fallback.
6. **Declared and recorded.** Policy mistakes (unknown action, dropping the `unique_key` or a column the schema still declares) fail at decoration. The asset records the policy in `pii` metadata, never the key.
7. **Engines that cannot enforce it refuse it.** Sling and Airbyte move rows without Phlo seeing them, so they raise `PhloConfigError` if given `pii`, as they do for `on_schema_change`.

## Consequences

- Losing or replacing the key breaks joins between old and new rows; rotating a key means re-ingesting. The key must be backed up with the project's secrets.
- Pseudonymised data is still personal data under most privacy regimes; this reduces exposure and is not anonymisation.
- Hashing is exact-match: normalisation (case, whitespace) is the source function's job.
- Only top-level columns are covered; nested structures need flattening or dropping in the source.
- Existing rows already in a table are not rewritten when `pii` is turned on later.
