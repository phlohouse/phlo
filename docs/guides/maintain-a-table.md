# Maintain a table

Tables get slower and larger as you write to them. Each write adds files, and files that no longer belong to the table stay in the bucket. Tidying a table fixes both.

## See what takes up space

In Observatory, open **Lakehouse**, then **Storage**. It lists every table by size and marks the ones worth tidying: those in many small files, and those with old versions that take space. **On this computer** shows what else fills the disk, such as backups and container images. Only administrators see this page.

From a terminal:

```bash
uv run phlo storage show
```

```text
41.0 GB free of 270.6 GB

Tables  412 tables, 18.4 GB
Table                 Size    Files  Old versions  Note
raw.machine_readings  6.2 GB  2,114  -             many small files
raw.stock_levels      3.1 GB     12  9.6 GB        -
```

Below the tables, the list shows what else fills this computer: data left by tools that you removed, container images that nothing uses, and logs. To delete one of these, use the name that `phlo storage show` gives it:

```bash
uv run phlo storage clear computer:build-cache
```

The command asks you to confirm, because deleting cannot be undone. All projects on the computer share the images and the build cache, but only what none of them uses is deleted.

## Tidy a table

Select **Tidy it** on the page, or run:

```bash
uv run phlo storage tidy raw.machine_readings
```

This does two things:

- It joins small files into larger ones, so queries open fewer files. Rows do not change, and people can read the table meanwhile.
- It deletes versions older than seven days. You cannot query those versions or go back to them afterwards. `--keep-days 30` keeps them for longer.

`--check` says what would go, and changes nothing. You can name several tables at once.

Joining small files writes new ones, and the old ones become an old version. An Iceberg table is therefore larger at first, and smaller once those files are older than the days you keep.

DuckLake keeps one history for all tables. Deleting the old versions of one table deletes those of every table, and the tables that were dropped before then.

## Tidy on a schedule

To tidy every table by itself, put a time in `phlo.yaml`. This does it every Sunday at 04:00:

```yaml
schedules:
  tidy: 0 4 * * 0
```

`uv run phlo upkeep set tidy` writes the same setting. The job does what `uv run phlo storage tidy --all` does, so it also deletes versions older than seven days. To keep them for longer:

```yaml
schedules:
  tidy:
    cron: 0 4 * * 0
    keep_days: 30
```

If a table fails, the others are still tidied. phlo does this itself while it is running, as one of [its own jobs](upkeep.md), so it is not among your runs. `uv run phlo upkeep` shows how the last run went.

## Bring back a dropped table

In Observatory, open **Data**, then **Tables**, and choose **Dropped**. It lists the tables that were dropped in the last 30 days, with who dropped them where that is known. Choose **Bring it back** next to one.

From a terminal:

```bash
uv run phlo storage dropped
uv run phlo storage undrop gold.budget
```

```text
Table        Dropped           By               Kept until
gold.budget  2026-12-24 09:12  ada@example.com  2026-12-31 09:12

  phlo storage undrop <table>   bring one back
```

The table comes back as it was just before the drop. It does not matter what dropped it: SQL, a script or another tool. If there is a table of that name again, add `--as gold.budget_before`. `--days 90` looks further back.

In SQL it is [`UNDROP TABLE`](change-tables-with-sql.md#bring-back-a-dropped-table).

How long a table can be brought back depends on where it is stored:

| Tables in | Until |
| --- | --- |
| Iceberg with Nessie, as on a lake | Somebody deletes its files or the history of the catalogue. Tidying other tables does neither. |
| DuckLake, as on a puddle and a pond | Any table is tidied. That deletes the tables that were dropped more than seven days before, or the days in `--keep-days`. |
| ClickHouse | About eight minutes after the drop. The list shows the time. The old name must be free, also when the table gets another. |

Delta tables, and Iceberg tables in another catalogue than Nessie, cannot be brought back this way. Use a [backup](back-up-and-restore.md).

If some of the files are gone, phlo refuses and does not bring back part of a table.

## Plan each step for an Iceberg table

When you want to see the exact files before anything is deleted, or set limits, use a plan. There are two jobs:

| Job | `--operation` | What it does |
| --- | --- | --- |
| Compact | `compact` | Rewrites many small files as fewer large ones, so queries open fewer files. |
| Clean up | `orphan_cleanup` | Deletes files that no version of the table uses any more. |

A third, `snapshot_expiry`, drops old table versions. With Nessie, the default catalogue, it usually finds nothing to do: Nessie keeps history as catalogue commits, so clean-up is what frees the space.

Every job is a plan first. Nothing changes until you apply the plan.

### See which tables need it

```bash
uv run phlo operations maintenance inventory
```

Each line has the table's file count, size and row count. A table with thousands of files and few megabytes is worth compacting.

### Compact a table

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
✓ compact on raw.events: succeeded
```

Compaction changes files, not rows. Readers see the same data before, during and after.

### Delete files nothing uses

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

`candidate_files` in the plan lists every file it would delete. A file is listed only if it is older than the window and no branch, no tag and no table version from inside the window uses it. A file that no version ever used may belong to a load that is still running, so it is listed only after seven days, also when the window is shorter. `uncommitted_files_kept` in the plan counts these. If the list is empty, the plan's status is `noop` and there is nothing to apply.

Read the list, then apply the plan as above. The files cannot be brought back, except from a [backup](back-up-and-restore.md).

### When a plan is refused

| Reason | What to do |
| --- | --- |
| `plan_expired` | A plan is valid for one hour. Plan again. |
| `confirmation token does not match the plan token` | The file was edited, or the token is from another plan. Plan again. |
| The table changed since the plan | Someone wrote to it. Plan again, at a quieter time. |
| A limit was exceeded | Read `candidate_files`. If the list is right, plan again with a higher limit. |

While files are deleted, nobody can go back to an earlier version of that table or bring it back with `undrop`; phlo says so, and it works once the clean-up is done. Going back to a version whose files are gone is refused.

phlo also refuses a clean-up when the catalogue cannot say which files are in use.

## Related

- [Retain data](retain-data.md) to delete old rows on a schedule. It also reclaims the space they used.
- [Back up and restore](back-up-and-restore.md) before you clean up a table for the first time.
