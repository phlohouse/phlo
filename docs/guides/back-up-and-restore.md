# Back up and restore a lakehouse

Use this runbook to back up a whole Phlo lakehouse and restore it in place. It works in any project made by `phlo init` and `phlo services init`, with no extra setup. The [backup and restore reference](../reference/backup-and-restore.md) lists exactly what is captured.

## Before you start

- Run the commands from the project root.
- Docker (or Podman) must be running. The stack itself can be running or stopped.
- If `phlo.yaml` keeps tables in a bucket outside the stack (an `object_store:` block), their files are not in a backup; the command says so. Keep them with the bucket's own versioning or replication. See [Keep tables in your own bucket](keep-tables-in-your-bucket.md).
- By default the stack pauses while the backup runs: every service except PostgreSQL is stopped and then started again. To keep it serving, see [Keep the stack running](#keep-the-stack-running).

## 1. Create a backup

```bash
uv run phlo backup create --reason "before schema change"
```

The command prints the backup id, for example `20261202T215903Z-5216c0`, and the restore command for it. The set is written to `.phlo/backups/<id>/`.

## 2. Verify it

```bash
uv run phlo backup verify <backup-id>
```

Verification checks the manifest and the SHA-256 of every file. Copy the set off the host, for example with `rsync -a .phlo/backups/<backup-id> <remote>/`, and verify the copy there too. The set contains your generated secrets. Store it like a secret. In a project that encrypts them with `phlo secrets encrypt`, the set holds only the encrypted `.phlo/secrets.sops.env`, but it still holds the data, so store it carefully. Restoring on another machine needs the project's age key there; see [Manage secrets](manage-secrets.md).

## 3. See what a restore would replace

```bash
uv run phlo restore <backup-id>
```

Without `--confirm` the command only verifies the set and lists the databases, volumes and project paths it would replace, followed by the exact command to run.

## 4. Restore

```bash
uv run phlo restore <backup-id> --confirm <backup-id>
```

The restore stops the stack, replaces secrets, project state, volumes and every PostgreSQL database, checks row counts and digests against the backup, and then recreates the services that were running. Add `--no-restart` to leave the stack stopped.

To restore a copied set, pass its path instead of the id:

```bash
uv run phlo restore /path/to/<backup-id> --confirm <backup-id>
```

## Send sets to an S3 bucket

Off by default. To keep an encrypted, immutable copy off this machine, add one block to `phlo.yaml`:

```yaml
backup:
  remote:
    endpoint: https://s3.eu-west-1.amazonaws.com   # no default; MinIO is host:port
    bucket: my-lakehouse-backups
    encryption: sse-s3                  # or {mode: sse-kms, key_id: <key>}
    object_lock: {mode: governance, days: 30}
```

Put the credentials in `.phlo/secrets/.env` (or the environment), never in `phlo.yaml`:

```bash
BACKUP_REMOTE_ACCESS_KEY=...
BACKUP_REMOTE_SECRET_KEY=...
```

Now `phlo backup create` uploads each finished set as well. Then:

```bash
uv run phlo backup list --remote                       # sets in the bucket
uv run phlo backup verify <backup-id> --remote         # downloads it if needed, then checks every digest
uv run phlo restore <backup-id> --remote --confirm <backup-id>
uv run phlo backup push <backup-id>                    # retry an upload that failed
```

Things to know:

- Object lock can only be enabled when a bucket is created. If `bucket` already exists without it, Phlo warns and uploads without retention; create a new bucket with object lock enabled and point `bucket` at it. Governance retention can be bypassed by an account with the right permission; compliance cannot, even by the root user.
- Pointing the endpoint at this project's own MinIO is allowed, but the backup then shares the machine with the data it protects. Phlo warns.
- Phlo deletes remote sets only if you ask it to prune them (see [Prune old sets](#prune-old-sets)); object-locked sets stay until their retention ends.
- `phlo doctor --security` reports whether a remote, encryption and object lock are configured.

## If a restore fails

The services stay stopped and the error names the step that failed. Fix the cause, for example free disk space, and run the same restore command again. Each run replaces everything from the backup, so a repeated run is safe.

## Keep the stack running

Off by default. Add to `phlo.yaml`:

```yaml
backup:
  online: true
```

or pass `--online` once. PostgreSQL is dumped while everything runs, then the object store is copied while it keeps serving queries. Only services that cannot be copied live (the API and Observatory) pause, for the few seconds their files take. Don't run table maintenance (snapshot expiry, orphan-file removal) during an online backup.

## Schedule backups

Off by default. One command installs a nightly backup in your machine's scheduler (cron on Linux and macOS, Task Scheduler on Windows) and records it in `phlo.yaml`:

```bash
uv run phlo backup schedule enable                 # 02:00 every night, host local time
uv run phlo backup schedule enable --cron "0 */6 * * *"
uv run phlo backup schedule status                 # next run, last run, any problem
uv run phlo backup schedule disable
```

Each run is `phlo backup run`: create a set (online if `backup.online` is set), upload it if `backup.remote` is set, and prune if `backup.retention` is set. Output goes to `.phlo/logs/backup-schedule.log`. `phlo doctor` reports a failed or missed run. The machine must be on and Docker running at the scheduled time. On macOS, a project under `~/Documents`, `~/Desktop` or `~/Downloads` needs Full Disk Access for `cron`; elsewhere it works as is.

## Prune old sets

Off by default: nothing is deleted until you set a policy.

```yaml
backup:
  retention:
    keep_last: 7
    keep_days: 30
    remote: true      # also prune backup.remote
```

```bash
uv run phlo backup prune           # what would be deleted
uv run phlo backup prune --apply   # delete it
```

A set is kept if any rule keeps it. The newest set and any set an upgrade can roll back to are always kept. Scheduled runs prune automatically.

## Recover to a point in time

Off by default. Point-in-time recovery takes PostgreSQL's databases (the Nessie catalogue, Dagster and the API) back to any moment, for example just before a bad deploy dropped a table.

```bash
uv run phlo backup pitr enable     # archive PostgreSQL's WAL; recreates PostgreSQL
uv run phlo backup create          # a base backup to recover from
uv run phlo backup pitr status     # how far back you can go
```

To recover:

```bash
uv run phlo restore --to 2026-12-08T14:30:00Z                # shows the base backup it will use
uv run phlo restore --to 2026-12-08T14:30:00Z --confirm <base-backup-id>
```

The stack stops, the current PostgreSQL data is kept as a volume named `<volume>-before-pitr-<time>`, and PostgreSQL replays its archive up to that time. Only PostgreSQL changes: the object store keeps its files, so an Iceberg table comes back to the snapshot it had at that time. Recover to a moment within your snapshot retention window, since files that snapshot expiry removed later cannot come back. Keep scheduled backups running: recovery reaches back only to the oldest kept base backup.

## Automate it

`phlo backup schedule enable` covers the usual case. To drive backups from your own scheduler instead, run `phlo backup run --json`: it prints a JSON result with `status` `success` (or `skipped` when another backup is running) and exits non-zero on failure, so the scheduler can alert. With [alerts](send-alerts.md) on, a failed backup sends a `backup_failed` alert itself.
