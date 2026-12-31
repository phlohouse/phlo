# Backup and restore

`phlo backup` captures a whole lakehouse as one consistent set, and `phlo restore` puts it back in place. Both work from the project's own `.phlo` Compose and environment files and need no extra configuration in a project made by `phlo init` and `phlo services init`. The engine is [`phlo.backup`](../../src/phlo/backup/engine.py).

## Commands

| Command | Effect |
| --- | --- |
| `phlo backup create [--reason TEXT] [--target DIR] [--no-upload] [--online\|--offline] [--skip-space-check] [--leave-stopped] [--json]` | Write a new backup set; with `backup.remote` configured, also upload it. `--online` keeps the stack serving (default: `backup.online`). Refuses to start, before stopping anything, when the target disk has less free space than the lakehouse holds plus 1 GB; `--skip-space-check` starts anyway. `--leave-stopped` does not start the services again once the backup is made; `phlo upgrade` uses it, so that nothing loads rows between its backup and the new version. Requires mutation authorisation for `backup.create`. |
| `phlo backup run [--json]` | One scheduled run: create (online when `backup.online` is set), upload, prune by `backup.retention`, record the outcome in `.phlo/backups/last-run.json`. |
| `phlo backup prune [--keep-last N] [--keep-days N] [--remote] [--apply] [--json]` | Show, or with `--apply` delete, the sets the retention policy no longer keeps, and archived WAL no kept base backup needs. |
| `phlo backup schedule enable [--cron EXPR]` / `disable` / `status` | Turn the scheduled backup on or off (`backup.schedule`); `status` shows the next run and whether the last one succeeded. |
| `phlo backup pitr enable` / `disable` / `status` | Turn WAL archiving for point-in-time recovery on or off (`backup.pitr`) and recreate PostgreSQL; `status` shows the archive and how far back recovery reaches. |
| `phlo backup push BACKUP [--json]` | Upload an existing set to `backup.remote`. |
| `phlo backup list [--remote] [--json]` | List the sets under `.phlo/backups`, or in `backup.remote`, newest first. |
| `phlo backup verify BACKUP [--remote] [--json]` | Check a set's manifest and every file digest. With `--remote`, a set that is not local is downloaded first. Exits `1` when the set fails. |
| `phlo restore BACKUP [--remote]` | Verify the set and describe what a restore would replace. Changes nothing. |
| `phlo restore BACKUP --confirm BACKUP_ID [--remote] [--no-restart] [--json]` | Replace the project's state with the set. Requires mutation authorisation for `restore`. |
| `phlo restore BACKUP --table SCHEMA.TABLE [--as SCHEMA.NAME] [--remote]` | Describe what bringing back that table would replace. `--table` can be repeated. Changes nothing. |
| `phlo restore BACKUP --table SCHEMA.TABLE [--as SCHEMA.NAME] --confirm BACKUP_ID [--keep-current] [--remote] [--json]` | [Bring back single tables](#single-tables) while the project runs. Requires mutation authorisation for `restore`. |
| `phlo backup tables BACKUP [--json]` | List the tables in a set. |
| `phlo restore --to TIME [--service NAME]` | Describe a point-in-time recovery of PostgreSQL: the base backup it would start from. Changes nothing. |
| `phlo restore --to TIME --confirm BASE_ID [--service NAME] [--no-restart] [--json]` | Recover PostgreSQL's databases to `TIME` (ISO 8601; UTC when no offset is given). |

`BACKUP` is a backup id from `phlo backup list` or a path to a set directory. `--confirm` must repeat the backup id exactly.

## What a backup captures

| Part | Captured as | Restored by |
| --- | --- | --- |
| PostgreSQL roles | `pg_dumpall --globals-only` | Idempotent `CREATE ROLE`/`ALTER ROLE`; the bootstrap superuser is left as the target's own |
| Every PostgreSQL database | `pg_dump -Fc` per database, including `phlo`, Dagster, Observatory, Nessie and any database an added service created | `DROP DATABASE ... WITH (FORCE)` then `pg_restore --create --exit-on-error` |
| Every other named volume | A byte-exact `tar` archive of the volume, for example `minio-data` (all Iceberg data and metadata files), `openmetadata-mysql-data` (the OpenMetadata catalogue) and `superset-home` | The volume is emptied and the archive extracted; a missing volume is created with Compose labels |
| Generated secrets | `.phlo/secrets.sops.env` (encrypted) or `.phlo/secrets/` (plaintext) | Replaced exactly |
| Environment layers and personal overrides | `.phlo/.env`, `.phlo/.env.local`, `.phlo/overrides/.env`, and the git-ignored `.phlo/overrides/compose.yaml` and `.phlo/compose.local.yaml` | Replaced exactly |
| Settings and access rules | `phlo.yaml`, the files it includes, and `access/`. A link is not followed, and left out | Replaced exactly. A settings file made after the backup is removed. A restored `phlo.yaml` shows as a change in git |
| Project runtime state | Every read-write bind mount inside the project except `domains/`, for example `notebooks/` and Nessie or Observatory state directories, and every path a service names in its `phlo.backup.state` label: a DuckLake project's catalogue and data on disk (`.phlo/ducklake`) and phlo-transform's engine state (`.phlo/transform`). Packages declare these through the `phlo.project_state` entry point, and `phlo services init` writes the label | Replaced exactly |

Excluded: `domains/` and the rest of the project root. Models and pipelines belong in git, and a restore leaves them as they are. Also excluded are `.phlo/logs`, `.phlo/backups`, and generated files listed in `.phlo/upgrade-baseline.json`, which `phlo services init` recreates. Read-only mounts and paths outside the project are not captured, and neither is data a service keeps inside its container instead of on a volume. A symlinked state path fails the backup rather than being followed, and so does a link inside the state that is absolute or leads outside the project, because a restore could not extract it.

Secrets travel with the data on purpose: database passwords and object-store keys are stored inside the volumes they protect, so a restore must bring back the matching secrets. Encrypted secrets stay encrypted in the set. Before it stops anything, restore checks that an age key on this machine opens the backup's secrets, and refuses otherwise. Restoring a set made before the project encrypted its secrets puts the plaintext file back and removes the encrypted one.

Optional services are covered automatically. The engine resolves every service in every profile with `docker compose config`, so a volume or bind mount added by `phlo services add` is included without a plugin.

## Consistency

By default (offline), every running service except `postgres` is stopped during `phlo backup create`, so writers cannot change data between parts. PostgreSQL stays up for the dumps and is stopped while volumes are archived. Exactly the services that were running are started again with `docker compose start` when the backup finishes, including when it fails. A successful backup returns once they are ready again; one that is not ready within 5 minutes is named in a warning, which `--json` output and `.phlo/backups/last-run.json` keep. Expect a short outage of the stack for the length of the backup.

### Disk use and resources

Each volume is streamed out of a throwaway, network-less helper container that runs with `--log-driver none`. Without it, the container engine's log driver (Docker's default `json-file` has no size limit) stored the whole archive stream again in the container's log, at about four times the volume's size, on the engine's own disk. On Docker Desktop with WSL 2 that disk is a virtual disk on the Windows system drive, so a large backup could fill the drive and take the machine down.

Before it stops anything, `phlo backup create` measures the copied volumes, PostgreSQL's data volume and the project state files, and refuses to start when the target disk has less free space than that plus 1 GB. Archives and dumps are compressed, so the set itself is usually smaller. It also removes helper containers (labelled `phlo.backup.helper=<project>`) and unfinished `.<id>.partial` directories in `.phlo/backups` that an interrupted earlier run left behind.

### Online backups (opt-in)

With `backup.online: true` in `phlo.yaml`, or `phlo backup create --online`, the stack keeps serving:

1. Every PostgreSQL database is dumped while everything runs. Each dump is a consistent snapshot, and the catalogue dump fixes which table versions exist.
2. Volumes and project state are copied next. A running service that writes copied state is stopped for that copy only, together with the running services that depend on it, unless it declares the Compose label `phlo.backup.online: "true"`. Exited setup jobs never cause a stop.
3. A volume copied while its service runs gets its content digest from the archive itself, and restore checks the volume against that digest.

A service whose volumes hold only what it can download again, such as a language model, declares `phlo.backup.volumes: "false"`, and no backup has them.

A service declares `phlo.backup.online` when it replaces files atomically (write, then rename) and only deletes files no committed catalogue state refers to. MinIO and the Dagster services declare it; the API (SQLite and settings files) does not, so it and Observatory pause for the few seconds their files take. Because data files are written before a catalogue commit names them, every table version in the dumped catalogue is in the copied object store. A file that snapshot expiry or orphan-file removal deletes while the copy runs can be missing, so do not schedule table maintenance at the same time as an online backup. The manifest records `mode` and `paused_services`.

A per-project lock at `.phlo/backup.lock` stops two backups or restores of one project running at once.

## Backup set layout

```text
.phlo/backups/<YYYYMMDDTHHMMSSZ-xxxxxx>/
  manifest.json
  postgres/globals.sql
  postgres/<database>.dump
  pitr/<service>.base.tar.gz      # only with backup.pitr on
  volumes/<volume>.tar.gz
  project/files.tar.gz
```

The set is written to a hidden `.<id>.partial` directory and renamed into place only after every part succeeds, so an interrupted backup never looks complete. Directories are mode `0700` and files `0600`, because the set holds secrets. `--target` writes the set under another directory instead.

`manifest.json` records the format (`phlo-backup`, version `1`), backup id, creation time, reason, Compose project name, installed phlo package versions, the image of every service, the services that were running, the names of the tables in the table store (`tables`, null when they could not be read), per-part evidence (row counts per table, volume content digests, captured paths) and the size and SHA-256 of every file.

## Verification

`phlo backup verify` and every restore check that:

- the manifest has the expected format and version, and its backup id matches the directory name;
- the PostgreSQL, volume and project parts are present;
- every file the manifest lists exists with the recorded size and SHA-256;
- no file is missing from or added to the set.

Verification proves the bytes and structure of the set. A restore proves that the data comes back.

## Restore

A restore runs in this order:

1. Verify the set and require `--confirm` to equal its backup id.
2. Stop every running service of the project.
3. Replace secrets, environment layers and project state paths.
4. Replace each volume's contents.
5. Start PostgreSQL, restore roles, then drop and restore every database.
6. Reconcile: exact row counts for every table (counted in the same PostgreSQL snapshot that the dump reads), volume content digests and file digests must match the manifest.
7. Recreate the services that were running with `docker compose up -d --wait`, so they read the restored secrets. With `--no-restart`, leave the stack stopped.

Restore is in place. PostgreSQL ends up holding exactly the backed-up databases, so a database created after the backup is dropped. A volume or project path that was absent at backup time is emptied or removed. A volume or path that the backup does not know about, for example from a service added later, is left alone.

If any step fails, services are left stopped and the error says so. Run the same restore again after fixing the cause; each run replaces everything from the set. If reconciliation finds a mismatch, the restore fails and PostgreSQL is stopped.

The PostgreSQL dumps are logical, so a set restores onto the same or a newer PostgreSQL major version. Volume archives are byte copies, so restore them with the same object-store image the backup recorded.

## Single tables

`phlo restore --table` leaves the project running and changes only the named tables. It runs in this order:

1. Verify the set and require `--confirm` to equal its backup id. Check that the set has the tables, and that the table store can take them in.
2. Open the set beside the project, in `.phlo/backups/.table-restore/`. A project with containers gets a second Compose project, `<project>-table-restore`, with new volumes, a network of its own and no published ports. It holds PostgreSQL and the services with the label `phlo.backup.tables: "true"`, and runs on the images of now. A project without containers gets a folder, and processes on free ports for the services that hold tables. A tool beside it that only runs in a container, such as ClickHouse, gets a container and volumes of its own, also on free ports.
3. Export the tables from there to Parquet files, in a container of the service that runs the project's work.
4. Import them with the project's own table store, in one step per table: readers see the old table or the new one. Compare the row count and the values of every column.
5. Remove the copy. This also happens when a step fails or somebody stops the command.

The import takes over the columns of then. What was loaded later is gone from the table, and those loads still count as done. On Iceberg, DuckLake and Delta the rows that were replaced stay in the table's history, or among the [dropped tables](../guides/maintain-a-table.md) when its columns were different, until maintenance removes them. ClickHouse keeps no history, so use `--keep-current` there if you may want them back.

| Limit | Reason |
| --- | --- |
| The table store must implement `TableTransferStore` | Iceberg, DuckLake, Delta and ClickHouse do |
| A backup from before a service was added does not have that service's tables | The copy leaves the service out, and says so |
| Tables outside the project, such as a Delta warehouse in your own bucket or a ClickHouse server elsewhere | They are not in the set. A store says so with [`OutsideTableStore`](plugin-api.md) |
| Iceberg and DuckLake with data files in your own bucket | Works while the files of then are still in the bucket: the catalogue in the set says which they are |
| Not with `audit.protect_main` | It allows no direct changes to published tables, and this is one. Restore the whole set |
| ClickHouse columns of the types `Variant` and `Dynamic` | A file cannot hold their values without changing them |
| A project whose orchestrator has no container to run commands in | Restore the whole set |

Free disk space for the unpacked set is checked before anything is written. A set made before phlo kept the list of tables is opened in the same way when `phlo backup tables` asks for it.

## Off-host copies

Sets are stored inside the project by default. Copy each set, for example with `rsync -a .phlo/backups/<id> <remote>`, to storage that does not share the host's disk, and run `phlo backup verify <path>` on the copy. `phlo restore <path> --confirm <id>` restores directly from a copied set.

## S3 destination (opt-in)

With a `backup.remote` block in `phlo.yaml` (see [configuration](configuration.md#backup)), `phlo backup create` also uploads the finished set to the bucket. Without it nothing changes: no network access, no extra files. The code is [`phlo.backup.remote`](../../src/phlo/backup/remote.py).

- One object per file under `<prefix>/<backup id>/`, `manifest.json` last. A set without a manifest is an interrupted upload and is not listed.
- `encryption` sends the server-side encryption header on every upload and the upload then reads the manifest object back; if the store does not report encryption, phlo warns. `sse-s3` works on AWS S3 and on MinIO with a KMS key configured (`MINIO_KMS_SECRET_KEY`); a store with no key rejects the upload and phlo says so. `sse-kms` needs `key_id` and an `https` endpoint.
- `object_lock` creates a missing bucket with object lock enabled, sets its default retention, and sets retention on every uploaded object. Object lock can be turned on only when a bucket is created. If the bucket already exists without it, phlo warns, explains the fix (create a new bucket with object lock and point `bucket` at it) and uploads without retention. It never creates a different bucket for you and never refuses.
- Pointing the endpoint at the project's own object store (any service that provides the `object_store` role), or at this host, is allowed; phlo warns that the backup shares the machine with the data.
- phlo deletes remote sets only when `backup.retention.remote` is `true` (or `phlo backup prune --remote`). A set whose objects are still under object-lock retention is reported as `locked` and kept; it does not fail the run. In a versioned bucket a delete adds delete markers, so the locked versions stay until their retention ends and a lifecycle rule removes non-current versions.
- A failed upload leaves the local set in place and exits non-zero; `phlo backup push <id>` retries it.

## Scheduled backups (opt-in)

`phlo backup schedule enable [--cron "0 2 * * *"]` writes `backup.schedule` to `phlo.yaml`. phlo's helper on the host then runs `phlo backup run` at that time, because a backup stops and starts services. `phlo upkeep` and the Upkeep page of Observatory list it with [phlo's other jobs](../guides/upkeep.md).

- The expression is a standard five-field cron schedule in the project's `timezone` (`@hourly`, `@daily`, `@weekly` and `@monthly` also work).
- `enable` starts the helper and sets it to start with the machine: an `@reboot` line in the user's crontab on Linux and macOS, on Windows a Task Scheduler task, which starts it when you sign in. Without `cron` the schedule still works, and the command warns that phlo has to be started by hand after a restart. `disable` removes it.
- `enable` and `disable` also remove the crontab line that an older version used to make backups.
- If a backup time passed while the machine was off or asleep, phlo makes one backup, five minutes after the helper is running again. A new schedule starts at its next time.
- With `helper: false`, phlo makes no scheduled backups, and `phlo doctor` says so. Run `phlo backup run` from a scheduler of your own instead.

Each run writes `.phlo/backups/last-run.json`. A run that finds another backup or restore running records `skipped`, not a failure. `phlo backup schedule status` shows the next run, the last run and any problem, and `phlo doctor` fails `backup.schedule` when the last run failed or no run has succeeded since the last scheduled time more than an hour ago.

## Pruning (opt-in)

```yaml
backup:
  retention:
    keep_last: 7      # the newest 7 sets
    keep_days: 30     # and every set younger than 30 days
    remote: false     # true also prunes backup.remote
```

A set is kept when any rule keeps it. Whatever the rules say, pruning never deletes the newest whole set, a set whose manifest cannot be read, or a set a saved upgrade can still roll back to. `phlo backup run` prunes after each backup; `phlo backup prune` shows the plan and deletes with `--apply`. Without a policy nothing is ever deleted. A set whose last check found damage does not count towards `keep_last`, and with `--apply` the newest kept set is read back before older ones go. In a bucket, only sets whose manifest names this project are considered, and the newest kept set counts only when all its files are there in full size.

## Point-in-time recovery (opt-in)

`phlo backup pitr enable` sets `backup.pitr: true`, renders the PostgreSQL service's `backup.pitr` overlay and recreates PostgreSQL. The overlay sets `archive_mode=on` and `archive_timeout=300`, gzips each finished WAL segment into the `postgres-wal-archive` volume, and labels the service `phlo.backup.pitr: postgres-wal`. Any PostgreSQL service that declares that label and `phlo.backup.pitr.archive` is handled the same way; the engine never names a service.

Every backup set taken while archiving is on also holds a physical base backup (`pg_basebackup -X fetch`) with its start WAL segment, timeline, data directory and completion time. Recovery reaches back to the oldest kept base backup and forward to the last archived segment; with `archive_timeout`, at most about five minutes of a quiet server's history is not yet archived, and a recovery first closes and archives the current segment.

`phlo restore --to TIME --confirm BASE_ID`:

1. Picks the newest base backup that finished at or before `TIME`, verifies its set, and refuses if the running image is a different PostgreSQL major version.
2. Archives the current WAL segment, then stops every service.
3. Copies the data volume to `<volume>-before-pitr-<timestamp>`, which nothing removes.
4. Empties the data volume, unpacks the base backup and writes the recovery settings (`restore_command`, `recovery_target_time`, `recovery_target_action = 'promote'`).
5. Starts PostgreSQL, waits for it to replay the archive and promote, then resets the recovery settings. If the archive ends before `TIME`, PostgreSQL stops, nothing else is started and the error names the kept copy.
6. Recreates the services that were running. The result reports the new timeline and the last replayed transaction time.

Only PostgreSQL's databases (the Nessie catalogue, Dagster, the API) move back in time. The object store and other volumes stay as they are. Data files are never rewritten in place, so a recovered catalogue still finds its files unless snapshot expiry or orphan-file removal deleted them after `TIME`: recover to a moment inside the snapshot retention window. Pruning removes archived WAL older than the oldest kept base backup. A full `phlo restore` that re-initialises PostgreSQL (a major-version rollback) empties the archive too, because the new server starts a new WAL history.

## Used by upgrades

`phlo upgrade` takes a backup with `create_backup` before it changes anything, and its rollback restores that set with `restore_backup(..., restart=False)` before starting the previous stack.

## Tests

- [Engine tests](../../tests/operations/test_lakehouse_backup.py) and [CLI tests](../../tests/cli/test_backup_cli.py).
- [Schedule, pruning, online and PITR tests](../../tests/backup/test_schedule_prune_pitr.py).
- The [recovery drill](../../scripts/recovery_drill.py) seeds an Iceberg table and run evidence on a real stack, backs it up, wipes the stack and its secrets, restores, and checks the rows, objects, secrets and evidence.
- The release golden path backs up, wipes and restores a fresh project.
