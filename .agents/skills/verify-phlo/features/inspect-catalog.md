# Inspect the catalog

After this checkout has materialised the csv-batch example, the user
lists Iceberg tables on a Nessie ref, describes `raw.events`, and reads
snapshot history. Proof is the JSON/table output showing the table,
schema fields, and at least one snapshot.

## Sub-features

- `catalog-tables` lists namespaces and tables on a ref.
- `catalog-describe` shows schema for `raw.events`.
- `catalog-history` shows snapshots written by the materialisation.

## How to get to it (user POV)

- `phlo catalog tables`
- `phlo catalog tables --format json --ref main`
- `phlo catalog describe raw.events --ref main`
- `phlo catalog history raw.events --ref main --format json`

## Driving it with the Phlo CLI

Preconditions:

- `verify-phlo doctor` reports `ok: true`.
- `dlt_events` for `2025-01-15` has already succeeded (see
  materialise-csv-partition). If `catalog tables` is empty, **stop**: the
  seed journey did not produce a table. Record the empty listing in
  Gotchas; do not invent rows.

- **List.** Run
  `verify-phlo cli --log-name catalog-tables -- catalog tables --format json --ref main`.
  Exit `0`. Payload includes `raw.events` (or a table/namespace pair that
  renders as `raw.events` in the human table).
- **Describe.** Run
  `verify-phlo cli --log-name catalog-describe -- catalog describe raw.events --ref main`.
  Exit `0`. Schema includes `event_id`, `id`, `name`, `value` (plus
  partition columns the run added).
- **History.** Run
  `verify-phlo cli --log-name catalog-history -- catalog history raw.events --ref main --format json`.
  Exit `0`. At least one snapshot is present.
- **Proof.** Save the three outputs. Listing without describe+history is
  incomplete for this feature.

## Gotchas

- `--ref` defaults to `main`. A WAP-enabled project may have written to
  another branch; csv-batch default is not WAP unless the user turned it
  on.
- `phlo catalog` talks to Nessie/Iceberg from the host using project env,
  not Trino. An empty list with a healthy Trino still means the table was
  not published.
- Do not read MinIO objects directly as a substitute for the catalog CLI.
