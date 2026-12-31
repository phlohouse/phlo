# Back up and restore a lakehouse

Make a copy of everything in your lakehouse, and put it back if something goes wrong. A backup holds the tables, the databases, the project's settings, who may do what, and its secrets. Models and pipelines are not in it: keep those in git. The [backup reference](../reference/backup-and-restore.md) has the full list.

You need no setup for the first four steps. The sections after them are extras: copies on another machine, a nightly schedule, and going back to an exact minute.

You can also do all of this from Observatory, on **Lakehouse**, then **Backups**: make a backup, check it, go back to it, get one table out of it, back up every day, and send copies to a bucket. Only administrators see that page, and each step shows the command that does the same.

A [puddle](run-a-puddle-or-pond.md) has everything on this page except [backups without a pause](#keep-the-stack-running) and [going back to an exact minute](#recover-to-a-point-in-time).

## Before you start

- Run the commands in your project's folder.
- Docker (or Podman) must be running, unless your project is a puddle without [tools in containers](add-a-tool.md#on-a-puddle). The stack itself can be running or stopped.
- Links in the project's state may only lead to places inside the project, by a relative path. A backup refuses any other link and names it, because it could not put it back.
- If your tables are in your own cloud bucket, the backup does not contain their files. Turn on versioning in the bucket itself. See [Keep tables in your own bucket](keep-tables-in-your-bucket.md).
- The services stop while the backup runs and start again afterwards. If you cannot have that, see [Keep the stack running](#keep-the-stack-running).

## 1. Create a backup

```bash
uv run phlo backup create --reason "before schema change"
```

The command prints the backup's id, for example `20261202T215903Z-5216c0`. The files are in `.phlo/backups/<id>/`.

## 2. Verify it

```bash
uv run phlo backup verify <backup-id>
```

This checks that every file is there and undamaged. `uv run phlo backup status` lists your backups, how each last check went, and whether backups run by themselves.

A backup on the same disk does not help if the disk breaks. Copy it to another machine:

```bash
rsync -a .phlo/backups/<backup-id> <remote>/
```

The backup contains your data and your passwords, so keep it somewhere that only the right people can open. If you [encrypt your secrets](manage-secrets.md), they are encrypted in the backup too, and you need the key to restore on another machine.

## 3. See what a restore would replace

```bash
uv run phlo restore <backup-id>
```

This changes nothing. It lists what would be replaced and prints the command that does it.

## 4. Restore

```bash
uv run phlo restore <backup-id> --confirm <backup-id>
```

**This replaces all current data with the data in the backup.** Anything newer is lost. If you may still need it, add `--keep-current`. phlo then makes a backup of today's data first, checks it, and prints its id.

phlo stops the services, puts everything back, compares it with the backup and starts the services again. Add `--no-restart` to leave them stopped. If the data is back but a service does not start, phlo says which one.

For a backup that is somewhere else, give its path:

```bash
uv run phlo restore /path/to/<backup-id> --confirm <backup-id>
```

## Bring back one table

You do not have to restore everything. If one table was dropped or got wrong rows, you can take only that table from a backup. Everything else keeps running and stays as it is.

First, see which tables are in the backup:

```bash
uv run phlo backup tables <backup-id>
```

Then name the table you want. As with a full restore, the first command changes nothing, and the second one restores the table:

```bash
uv run phlo restore <backup-id> --table raw.orders
uv run phlo restore <backup-id> --table raw.orders --confirm <backup-id>
```

The table gets back the rows and columns it had when the backup was made. If you want to compare first, restore it under another name, next to the current table:

```bash
uv run phlo restore <backup-id> --table raw.orders --as raw.orders_before --confirm <backup-id>
```

phlo opens the backup in a separate place next to your project, copies the table over, compares every column, and then removes that place. This takes about half a minute for a small lakehouse. A large one takes longer, because the whole backup has to be unpacked first. You also need enough free disk space to unpack it.

Things to know:

- To bring back several tables, repeat `--table`.
- Loads made after the backup still count as done, but their rows are no longer in the table. Run them again with `uv run phlo backfill`, or with `uv run phlo run <asset> --full-refresh`.
- Tables built from this one, such as models, do not change by themselves. Build them again.
- Your project must be running, because the table goes back in through the project's own table store.
- If you dropped the table only recently, [`phlo storage undrop`](maintain-a-table.md) may bring it back without a backup.

## Send sets to an S3 bucket

phlo can send each backup to an S3 bucket: storage at Amazon or a service that works the same way.

```bash
uv run phlo backup remote on --endpoint https://s3.eu-west-1.amazonaws.com --bucket my-lakehouse-backups
```

For a project on [a machine that sleeps](run-a-puddle-on-fly.md), that machine makes the backups and needs the key too.

The command asks for the bucket's access key, and tries the bucket before it changes anything. Add `--lock-days 30` to stop anyone from deleting a backup for 30 days. `uv run phlo backup remote off` stops the uploads and leaves the copies in the bucket alone.

The command writes this to `phlo.yaml`, and the key to the project's secrets. You can also write it yourself, and store the key with `uv run phlo secrets set BACKUP_REMOTE_ACCESS_KEY` and `uv run phlo secrets set BACKUP_REMOTE_SECRET_KEY`:

```yaml
backup:
  remote:
    endpoint: https://s3.eu-west-1.amazonaws.com   # no default; MinIO is host:port
    bucket: my-lakehouse-backups
    encryption: sse-s3                  # or {mode: sse-kms, key_id: <key>}
    object_lock: {mode: governance, days: 30}
```

From now on, `phlo backup create` also uploads the backup. You can use the bucket directly:

```bash
uv run phlo backup list --remote                       # sets in the bucket
uv run phlo backup verify <backup-id> --remote         # downloads it if missing or damaged, then checks every digest
uv run phlo restore <backup-id> --remote --confirm <backup-id>
uv run phlo backup push <backup-id>                    # retry an upload that failed
```

Things to know:

- A bucket gets object lock when you create it. If yours does not have it, `remote on --lock-days` refuses and changes nothing. With the setting written by hand, phlo warns you and uploads without the lock. With `governance`, an account with special permission can still delete early. With `compliance`, nobody can.
- Do not use the object store of this project. The backup would be on the same machine as the data. phlo warns you if you do.
- Several projects can share a bucket. `backup list --remote` says which project another one's backup is of, and phlo only deletes backups of the project you are in.
- phlo never deletes from the bucket unless you [ask it to](#prune-old-sets).
- `uv run phlo doctor --security` tells you whether this is set up.

## If a restore fails

phlo checks the backup and the free disk space first. If the restore cannot work, it stops there and changes nothing. It needs room for the backup's files beside the current ones, which stay until the new ones are in place.

If a later step fails, the services stay stopped and the error names the step. Fix the cause and run the same restore command again. Each run replaces everything from the backup, so a repeated run is safe.

## Keep the stack running

To back up while people use the data, add this to `phlo.yaml`:

```yaml
backup:
  online: true
```

For a single backup, use `uv run phlo backup create --online`. Only the API and Observatory pause, for a few seconds. Do not run [table maintenance](maintain-a-table.md) at the same time, because it deletes files that the backup may be copying.

## Schedule backups

Make a backup every night. phlo does this itself while it is running, as one of [its own jobs](upkeep.md).

```bash
uv run phlo backup schedule enable                 # 02:00 every night, on the project's clock
uv run phlo backup schedule enable --cron "0 */6 * * *"
uv run phlo backup schedule enable --keep-days 30  # and delete those older than 30 days
uv run phlo backup schedule status                 # next run, last run, any problem
uv run phlo backup schedule disable
```

The time is in the `timezone` set in `phlo.yaml`, or in UTC if you have not set one. If the computer was off at that time, phlo makes the backup a few minutes after it is running again. The scheduled backup also uploads to your bucket and deletes old backups, if you have set those up.

`schedule enable` also makes phlo's helper start with the computer, so that backups continue after a restart. On Linux and macOS this needs `cron`. After a restart, the helper does not have the variables of your shell. If a backup needs one of them to open your secrets or your bucket, the command tells you which one.

To see whether it worked, use `uv run phlo backup schedule status`, or open **Lakehouse**, then **Upkeep** in Observatory. With [alerts](send-alerts.md) on, you get a message when one fails.

## Prune old sets

Backups stay until you say how many to keep. Add this to `phlo.yaml`:

```yaml
backup:
  retention:
    keep_last: 7
    keep_days: 30
```

If you [send copies to a bucket](#send-sets-to-an-s3-bucket), add `remote: true` under `retention` to delete old ones there too.

```bash
uv run phlo backup prune           # what would be deleted
uv run phlo backup prune --apply   # delete it
```

This keeps the last 7 backups and everything from the last 30 days. phlo never deletes the newest one, or one that you may need to undo an upgrade. A damaged backup does not count as one of the 7, and phlo reads the newest one back before it deletes older ones. Scheduled backups delete old ones by themselves.

## Recover to a point in time

A backup takes you back to when it was made. With this extra, you can go back to any minute since, for example just before someone deleted a table by mistake. phlo keeps a running record of every change to its PostgreSQL databases, which hold the list of tables, the runs and the API's data.

Turn it on, then make a backup to start from:

```bash
uv run phlo backup pitr enable     # restarts PostgreSQL
uv run phlo backup create          # the starting point
uv run phlo backup pitr status     # how far back you can go
```

To go back, give the time in UTC. The first command only shows what it will do, and the backup's id. The second does it:

```bash
uv run phlo restore --to 2026-12-08T14:30:00Z                # changes nothing
uv run phlo restore --to 2026-12-08T14:30:00Z --confirm <base-backup-id>
```

The services stop, and each table goes back to how it was at that time. phlo keeps the current databases in a volume named `<volume>-before-pitr-<time>`, in case you want them back.

Two limits:

- You can go back only as far as your oldest backup.
- You cannot go back to a version of a table whose files have since been [deleted by maintenance](maintain-a-table.md).

## Use your own scheduler

If you already have a scheduler, let it run `uv run phlo backup run --json`. The result has a `status` of `success`, or `skipped` when another backup is still running. If the backup fails, so does the command.
