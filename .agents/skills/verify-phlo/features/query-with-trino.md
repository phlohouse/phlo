# Query with Trino

The user reads rows this checkout published, through the generated
query engine. For csv-batch,
`SELECT event_id, name, value FROM raw.events` on catalog `iceberg`
returns the two seeded events with partition suffix `2025-01-15`.

## Sub-features

- `trino-query-cli` runs a one-shot SQL statement.
- `trino-shell` opens an interactive session (`phlo trino --catalog iceberg`).
  Agents should prefer `phlo trino query` so the statement is logged.

## How to get to it (user POV)

- `phlo trino query --catalog iceberg "SELECT event_id, name, value FROM raw.events"`
- Alternate: `phlo trino --catalog iceberg` then type SQL, `quit` to leave.

## Driving it with the Phlo CLI

Preconditions:

- `verify-phlo doctor` reports `ok: true`.
- `raw.events` exists (`phlo catalog tables`). If the table is missing,
  this feature has failed its precondition; do not query a different
  catalog to manufacture rows.

- **Query.** Run
  `verify-phlo cli --log-name trino-query -- trino query --catalog iceberg "SELECT event_id, name, value FROM raw.events"`.
  Exit `0`.
- **Proof.** Stdout contains both
  `1-2025-01-15` with `alpha` / `10` and `2-2025-01-15` with `beta` / `20`
  (CSV header format `CSV_HEADER_UNQUOTED` by default). Save stdout as
  evidence. A successful `SELECT 1` is not this feature.

## Gotchas

- Interactive `phlo trino` needs a TTY; do not use it in this harness.
- Mutating SQL is authorization-gated. This journey is a read.
- Host `TRINO_PORT` is the published port; the CLI uses Compose exec into
  the container, so it does not need the host port. Doctor still confirms
  the container is the one from this Compose project.
