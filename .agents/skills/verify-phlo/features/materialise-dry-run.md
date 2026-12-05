# Materialise dry-run

`--dry-run` on this checkout's `phlo materialize` must show the planned
Dagster command (or JSON `status: planned`) and must **not** publish
`raw.events`. Proof is a catalog listing that is identical before and
after the dry-run. This does **not** prove the write path; use
materialise-csv-partition for that.

## Sub-features

- `dry-run-text` prints the planned command without executing it.
- `dry-run-json` emits `reason_code=materialization_planned`.
- `dry-run-skips-write` leaves the catalog unchanged.

## How to get to it (user POV)

- `phlo materialize dlt_events --partition 2025-01-15 --dry-run`
- `phlo materialize dlt_events --partition 2025-01-15 --dry-run --json`

## Driving it with the Phlo CLI

Preconditions:

- `verify-phlo doctor` reports `ok: true`.
- Prefer a **fresh** launch where `raw.events` does not exist, so a
  mistaken real run is obvious. If the table already exists, capture its
  history snapshot count before and after; it must not increase.

- **Baseline catalog.** Run
  `verify-phlo cli --log-name dry-run-catalog-before -- catalog tables --format json --ref main`.
- **Dry-run JSON.** Run
  `verify-phlo cli --log-name dry-run -- materialize dlt_events --partition 2025-01-15 --dry-run --json`.
  Exit `0`. JSON `status` is `planned` and `reason_code` is
  `materialization_planned`. Stdout must not contain
  `Successfully materialized dlt_events`.
- **After catalog.** Repeat `catalog tables --format json --ref main` as
  `dry-run-catalog-after`. The set of tables matches the baseline. On a
  fresh project, `raw.events` is still absent.
- **Proof.** Keep before/after catalog JSON plus the dry-run payload.
  Trusting the flag name without the second catalog read is not proof.

## Gotchas

- Non-WAP dry-run still **resolves** the Dagster container name (Docker
  must be up) but must not `docker exec` the materialisation. If doctor
  failed, do not interpret a CLI error as "dry-run skipped the write".
- WAP-enabled projects print `WAP dry run - would launch …` instead of
  argv JSON `selection`. csv-batch default is not WAP.
- A later real `phlo materialize` without `--dry-run` is a different
  feature.
