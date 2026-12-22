# Maintain an Iceberg table

Tables get slower and larger as you write to them. Each write adds files, and files that no longer belong to the table stay in the bucket. Two jobs fix that:

| Job | `--operation` | What it does |
| --- | --- | --- |
| Compact | `compact` | Rewrites many small files as fewer large ones, so queries open fewer files. |
| Clean up | `orphan_cleanup` | Deletes files that no version of the table uses any more. |

A third, `snapshot_expiry`, drops old table versions. With Nessie, the default catalogue, it usually finds nothing to do: Nessie keeps history as catalogue commits, so clean-up is what frees the space.

Every job is a plan first. Nothing changes until you apply the plan.

## See which tables need it

```bash
uv run phlo operations maintenance inventory
```

Each line has the table's file count, size and row count. A table with thousands of files and few megabytes is worth compacting.

## Compact a table

Save a plan:

```bash
uv run phlo operations maintenance plan \
  --operation compact \
  --table raw.events \
  --json > .phlo/maintenance-plan.json
```

Open the file and read `planned`: the table, its file count and the statement that will run. Copy `plan_token`, then apply that plan:

```bash
uv run phlo operations maintenance apply \
  --plan .phlo/maintenance-plan.json \
  --confirmation-token <plan_token>
```

```text
Maintenance compact on raw.events: succeeded
```

Compaction changes files, not rows. Readers see the same data before, during and after.

## Delete files nothing uses

This job deletes, so it needs limits. Set the age a file must have, and the most it may remove:

```bash
uv run phlo operations maintenance plan \
  --operation orphan_cleanup \
  --table raw.events \
  --retention-hours 168 \
  --max-affected-objects 1000 \
  --max-affected-bytes 10000000000 \
  --json > .phlo/maintenance-plan.json
```

`candidate_files` in the plan lists every file it would delete. A file is listed only if it is older than the window and no branch, no tag and no table version from inside the window uses it. If the list is empty, the plan's status is `noop` and there is nothing to apply.

Read the list, then apply the plan as above. The files cannot be brought back, except from a [backup](back-up-and-restore.md).

## When a plan is refused

| Reason | What to do |
| --- | --- |
| `plan_expired` | A plan is valid for one hour. Plan again. |
| `confirmation token does not match the plan token` | The file was edited, or the token is from another plan. Plan again. |
| The table changed since the plan | Someone wrote to it. Plan again, at a quieter time. |
| A limit was exceeded | Read `candidate_files`. If the list is right, plan again with a higher limit. |

phlo also refuses a clean-up when the catalogue cannot say which files are in use.

## Related

- [Retain data](retain-data.md) to delete old rows on a schedule. It also reclaims the space they used.
- [Back up and restore](back-up-and-restore.md) before you clean up a table for the first time.
