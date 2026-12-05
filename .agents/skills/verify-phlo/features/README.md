# Phlo verification map

This directory is the maintained source for verifying user-facing Phlo
behaviour on a real lakehouse. Read this index, then the matching feature
file, before driving the app.

## Baseline preconditions

- Launch with `.agents/skills/verify-phlo/helpers/verify-phlo launch` so the
  instance is a disposable `csv-batch` project driven by **this
  checkout's CLI** (service images as declared here; `PHLO_VERIFY_DEV=1`
  for in-container bind mounts).
- Host ports come from the run's `ports.json`, not the documented defaults.
- Seed CSV is `data/events.csv` with rows `(1, alpha, 10)` and
  `(2, beta, 20)`. The only generated ingestion asset is `dlt_events`.
- Run `verify-phlo doctor` and require `ok: true` before any drive.
- Never attach to a Compose project that this run did not start.

## Driving conventions

- Start every recipe from the launched baseline unless the feature lists
  extra preconditions (for example a completed materialisation).
- Prefer CLI commands from the skill body. For Observatory, prefer ARIA
  names (`Assets`, `Primary navigation`) over CSS or coordinates.
- Treat command text as literal. Keep `2025-01-15` and `dlt_events`
  unchanged unless the feature says otherwise.
- Run CLI actions through `verify-phlo cli -- …`.
- Restore nothing global; the project is disposable. Keep evidence.

## Proof and skip reporting

- Capture the user action and the resulting state.
- CLI proof includes argv, stdout, stderr, and exit code.
- Mutation proof includes a second user-facing read (catalog, Trino, or
  Observatory Assets).
- Record the feature file used in the evidence log name.
- If a seed or service is missing, report failure in that feature's
  Gotchas. Do not shorten the journey to make it pass.

## Features

- [Materialise a CSV partition](./materialise-csv-partition.md) — first
  pipeline: run `dlt_events` for `2025-01-15`.
- [Inspect the catalog](./inspect-catalog.md) — list, describe, and show
  history for `raw.events`.
- [Query with Trino](./query-with-trino.md) — SQL on `iceberg.raw.events`.
- [Observatory assets](./observatory-assets.md) — Assets page for the
  materialised table.
- [Materialise dry-run](./materialise-dry-run.md) — `--dry-run` plans and
  does not write the table.
