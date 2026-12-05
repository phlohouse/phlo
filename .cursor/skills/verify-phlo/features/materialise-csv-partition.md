# Materialise a CSV partition

A user asks Phlo to run the csv-batch ingestion asset for one completed day.
The run reads `data/events.csv`, validates rows, and publishes Iceberg table
`raw.events` on the Nessie `main` ref. Success is a CLI materialisation
message **and** the table visible through the catalog.

## Sub-features

- `materialise-cli` launches `dlt_events` for partition `2025-01-15`.
- `materialise-log` streams the Dagster run log to the terminal.
- `materialise-catalog` leaves `raw.events` listed on `main`.

## How to get to it (user POV)

- From the project directory, after the stack is up: run
  `phlo materialize dlt_events --partition 2025-01-15`.
- Alternate: Dagster UI at `http://127.0.0.1:$DAGSTER_PORT/`, select asset
  `dlt_events`, Materialize, partition `2025-01-15`. The CLI is the
  documented default.

## Driving it with the Phlo CLI

Preconditions:

- `verify-phlo doctor` reports `ok: true`.
- `data/events.csv` still has the two positive rows from the template.
- `phlo catalog tables --format json --ref main` does not yet list
  `raw.events` (fresh launch). If it does, this is not a first-run proof;
  record the pre-existing table and still assert row contents after.

- **Plan check (optional).** Run
  `verify-phlo cli --log-name materialise-plan -- materialize dlt_events --partition 2025-01-15 --dry-run --json`.
  Exit `0`, JSON `status` is `planned`. Catalog still has no `raw.events`
  if it did not before.
- **Materialise.** Run
  `verify-phlo cli --log-name materialise -- materialize dlt_events --partition 2025-01-15`.
  Exit `0`. Stdout contains `Successfully materialized dlt_events`.
- **Confirm catalog.** Run
  `verify-phlo cli --log-name catalog-after -- catalog tables --format json --ref main`.
  Output lists `raw.events`.
- **Proof.** Keep both logs plus the catalog JSON in
  `evidence/<run-id>/`. A green Dagster asset without `raw.events` is not
  proof.

## Gotchas

- Today's date is not a valid daily partition (the day is still open). The
  template's next-step date is `2025-01-15`; do not replace it.
- Asset key is `dlt_events`, not `csv_events` (the Python function name).
- First start pulls images and can take several minutes; doctor must pass
  before this recipe.
- Launch moves `pyproject.toml` aside so the Dagster code server does not
  `uv pip install` from PyPI. That is scaffolding, not a user step. A
  normal `phlo init` project keeps the file and needs index access from
  the container on first boot.
- The host CLI from a **newer checkout** can call
  `python -m phlo_dagster.tagged_materialize` which tagged Dagster images
  may not ship. `PHLO_VERIFY_DEV=1` bind-mounts the repo but then `uv pip`
  needs PyPI from inside Compose. Do not mix checkout `phlo-dagster` with
  an older image `phlo` on PYTHONPATH; plugin discovery then reports
  iceberg as missing or imports fail. Report that failure; do not fake a
  table write.
- If `data/events.csv` is missing or `value` is negative after a tutorial
  edit, validation fails and `raw.events` must stay absent or unchanged.
  Report that failure; do not bypass validation.
