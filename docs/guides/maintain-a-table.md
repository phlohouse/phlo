# Maintain an Iceberg table

Use this runbook to compact a table, expire snapshots or remove unreferenced files with a bound, reviewable plan.

## Before you start

- Run the commands from the project root.
- Confirm the table name and Nessie reference.
- Ensure that your operator identity can authorise `operations.maintenance.apply`.
- Choose safety limits that fit the table before expiring snapshots.

## 1. Inspect the maintenance inventory

```bash
phlo operations maintenance inventory
```

Confirm that the target table and its current maintenance state appear in the output.

## 2. Save a plan

For compaction, save the read-only plan to a file:

```bash
phlo operations maintenance plan \
  --operation compact \
  --table <catalog.schema.table> \
  --format json > .phlo/maintenance-plan.json
```

For snapshot expiry, set explicit safety limits:

```bash
phlo operations maintenance plan \
  --operation snapshot_expiry \
  --table <catalog.schema.table> \
  --max-affected-objects <count> \
  --max-affected-bytes <bytes> \
  --format json > .phlo/maintenance-plan.json
```

To remove files under the table that no live table state reaches any more (old data and metadata that only expired history pointed at), plan `orphan_cleanup` the same way, with a `--retention-hours` window:

```bash
phlo operations maintenance plan \
  --operation orphan_cleanup \
  --table <schema.table> \
  --retention-hours 168 \
  --max-affected-objects <count> \
  --max-affected-bytes <bytes> \
  --format json > .phlo/maintenance-plan.json
```

The plan lists every file it would delete (`candidate_files`). Only files older than the window are candidates. On a catalog that keeps branches, tags or commit history (Nessie does), a file stays if any branch or tag head, or any state from inside the window, still reaches it; the plan records this as `catalog_ref_evidence`. If the catalog cannot answer, or the table is marked `gc.enabled=false` and no catalog can list its live states, apply is refused.

On Nessie, `snapshot_expiry` usually finds nothing to expire: Nessie keeps table history as catalog commits, with one snapshot in each table metadata file, so the space is reclaimed by `orphan_cleanup` instead.

Review the operation, table, reference, affected objects, affected bytes, `expires_at`, and `plan_token` in the saved JSON. The plan step does not change the table.

A plan can be applied for one hour after it is made. The `plan_token` is a digest of the whole plan, its expiry included, so a plan edited after it was made no longer matches its token.

## 3. Apply the current plan

Apply only the reviewed plan. Replace `<plan-token>` with the exact `plan_token` from the file:

```bash
phlo operations maintenance apply \
  --plan .phlo/maintenance-plan.json \
  --confirmation-token <plan-token>
```

The command rejects a changed table, an expired plan (`plan_expired`: plan again), or a token that does not match the plan.

## Verify the result

```bash
phlo catalog history <schema.table>
phlo operations maintenance inventory
```

Confirm that the catalog history contains the expected maintenance result and that the table remains readable.
