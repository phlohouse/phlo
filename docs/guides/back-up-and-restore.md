# Back up and restore a lakehouse

Make a copy of everything in your lakehouse, and put it back if something goes wrong. A backup holds the tables, the databases, the project's settings and its secrets. The [backup reference](../reference/backup-and-restore.md) has the full list.

You need no setup for the first four steps. The sections after them are extras: copies on another machine, a nightly schedule, and going back to an exact minute.

## Before you start

- Run the commands in your project's folder.
- Docker (or Podman) must be running. The stack itself can be running or stopped.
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

This checks that every file is there and undamaged.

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

**This replaces all current data with the data in the backup.** Anything newer is lost. If you may still need it, make a backup first.

Phlo stops the services, puts everything back, compares it with the backup and starts the services again. Add `--no-restart` to leave them stopped.

For a backup that is somewhere else, give its path:

```bash
uv run phlo restore /path/to/<backup-id> --confirm <backup-id>
```

## Send sets to an S3 bucket

Phlo can send each backup to an S3 bucket: storage at Amazon or a service that works the same way. Add this to `phlo.yaml`:

```yaml
backup:
  remote:
    endpoint: https://s3.eu-west-1.amazonaws.com   # no default; MinIO is host:port
    bucket: my-lakehouse-backups
    encryption: sse-s3                  # or {mode: sse-kms, key_id: <key>}
    object_lock: {mode: governance, days: 30}
```

`object_lock` stops anyone from deleting a backup for 30 days. Leave the line out if you do not want that.

Store the bucket's access key. Each command asks for the value:

```bash
uv run phlo secrets set BACKUP_REMOTE_ACCESS_KEY
uv run phlo secrets set BACKUP_REMOTE_SECRET_KEY
```

From now on, `phlo backup create` also uploads the backup. You can use the bucket directly:

```bash
uv run phlo backup list --remote                       # sets in the bucket
uv run phlo backup verify <backup-id> --remote         # downloads it if needed, then checks every digest
uv run phlo restore <backup-id> --remote --confirm <backup-id>
uv run phlo backup push <backup-id>                    # retry an upload that failed
```

Things to know:

- A bucket gets object lock when you create it. If yours does not have it, Phlo warns you and uploads without the lock. With `governance`, an account with special permission can still delete early. With `compliance`, nobody can.
- Do not use the MinIO of this project. The backup would be on the same machine as the data.
- Phlo never deletes from the bucket unless you [ask it to](#prune-old-sets).
- `uv run phlo doctor --security` tells you whether this is set up.

## If a restore fails

The services stay stopped and the error names the step that failed. Fix the cause, for example free disk space, and run the same restore command again. Each run replaces everything from the backup, so a repeated run is safe.

## Keep the stack running

To back up while people use the data, add this to `phlo.yaml`:

```yaml
backup:
  online: true
```

For a single backup, use `uv run phlo backup create --online`. Only the API and Observatory pause, for a few seconds. Do not run [table maintenance](maintain-a-table.md) at the same time, because it deletes files that the backup may be copying.

## Schedule backups

Make a backup every night. This uses the scheduler of your computer: cron on Linux and macOS, Task Scheduler on Windows.

```bash
uv run phlo backup schedule enable                 # 02:00 every night, host local time
uv run phlo backup schedule enable --cron "0 */6 * * *"
uv run phlo backup schedule status                 # next run, last run, any problem
uv run phlo backup schedule disable
```

The computer must be on and Docker running at that time. The scheduled backup also uploads to your bucket and deletes old backups, if you have set those up.

To see whether it worked, use `uv run phlo backup schedule status`, or read `.phlo/logs/backup-schedule.log`. With [alerts](send-alerts.md) on, you get a message when one fails.

On macOS, do not keep the project under `~/Documents`, `~/Desktop` or `~/Downloads`, or give `cron` Full Disk Access in System Settings. Otherwise macOS does not let it read the files.

## Prune old sets

Backups stay until you say how many to keep. Add this to `phlo.yaml`:

```yaml
backup:
  retention:
    keep_last: 7
    keep_days: 30
    remote: true      # also delete from the bucket
```

```bash
uv run phlo backup prune           # what would be deleted
uv run phlo backup prune --apply   # delete it
```

This keeps the last 7 backups and everything from the last 30 days. Phlo never deletes the newest one, or one that you may need to undo an upgrade. Scheduled backups delete old ones by themselves.

## Recover to a point in time

A backup takes you back to when it was made. With this extra, you can go back to any minute since, for example just before someone deleted a table by mistake. Phlo keeps a running record of every change to its PostgreSQL databases, which hold the list of tables, the runs and the API's data.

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

The services stop, and each table goes back to how it was at that time. Phlo keeps the current databases in a volume named `<volume>-before-pitr-<time>`, in case you want them back.

Two limits:

- You can go back only as far as your oldest backup.
- You cannot go back to a version of a table whose files have since been [deleted by maintenance](maintain-a-table.md).

## Use your own scheduler

If you already have a scheduler, let it run `uv run phlo backup run --json`. The result has a `status` of `success`, or `skipped` when another backup is still running. If the backup fails, so does the command.
