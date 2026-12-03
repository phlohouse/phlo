# Backup and restore

`phlo backup` captures a whole lakehouse as one consistent set, and `phlo restore` puts it back in place. Both work from the project's own `.phlo` Compose and environment files and need no extra configuration in a project made by `phlo init` and `phlo services init`. The engine is [`phlo.backup`](../../src/phlo/backup/engine.py).

## Commands

| Command | Effect |
| --- | --- |
| `phlo backup create [--reason TEXT] [--target DIR] [--no-upload] [--json]` | Write a new backup set; with `backup.remote` configured, also upload it. Requires mutation authorisation for `backup.create`. |
| `phlo backup push BACKUP [--json]` | Upload an existing set to `backup.remote`. |
| `phlo backup list [--remote] [--json]` | List the sets under `.phlo/backups`, or in `backup.remote`, newest first. |
| `phlo backup verify BACKUP [--remote] [--json]` | Check a set's manifest and every file digest. With `--remote`, a set that is not local is downloaded first. Exits `1` when the set fails. |
| `phlo restore BACKUP [--remote]` | Verify the set and describe what a restore would replace. Changes nothing. |
| `phlo restore BACKUP --confirm BACKUP_ID [--remote] [--no-restart] [--json]` | Replace the project's state with the set. Requires mutation authorisation for `restore`. |

`BACKUP` is a backup id from `phlo backup list` or a path to a set directory. `--confirm` must repeat the backup id exactly.

## What a backup captures

| Part | Captured as | Restored by |
| --- | --- | --- |
| PostgreSQL roles | `pg_dumpall --globals-only` | Idempotent `CREATE ROLE`/`ALTER ROLE`; the bootstrap superuser is left as the target's own |
| Every PostgreSQL database | `pg_dump -Fc` per database, including `phlo`, Dagster, Observatory, Nessie and any database an added service created | `DROP DATABASE ... WITH (FORCE)` then `pg_restore --create --exit-on-error` |
| Every other named volume | A byte-exact `tar` archive of the volume, for example `minio-data` (all Iceberg data and metadata files), `openmetadata-mysql-data` (the OpenMetadata catalog) and `superset-home` | The volume is emptied and the archive extracted; a missing volume is created with Compose labels |
| Generated secrets | `.phlo/secrets.sops.env` (encrypted) or `.phlo/secrets/` (plaintext) | Replaced exactly |
| Environment layers and personal overrides | `.phlo/.env`, `.phlo/.env.local`, `.phlo/overrides/.env`, and the git-ignored `.phlo/overrides/compose.yaml` and `.phlo/compose.local.yaml` | Replaced exactly |
| Project runtime state | Every read-write bind mount inside the project, for example `notebooks/` and Nessie or Observatory state directories | Replaced exactly |

Excluded: the project root itself, `.phlo/logs`, `.phlo/backups`, and generated files listed in `.phlo/upgrade-baseline.json`, which `phlo services init` recreates. Read-only mounts and paths outside the project are not captured, and neither is data a service keeps inside its container instead of on a volume. A symlinked state path fails the backup rather than being followed.

Secrets travel with the data on purpose: database passwords and object-store keys are stored inside the volumes they protect, so a restore must bring back the matching secrets. Encrypted secrets stay encrypted in the set. Before it stops anything, restore checks that an age key on this machine opens the backup's secrets, and refuses otherwise. Restoring a set made before the project encrypted its secrets puts the plaintext file back and removes the encrypted one.

Optional services are covered automatically. The engine resolves every service in every profile with `docker compose config`, so a volume or bind mount added by `phlo services add` is included without a plugin.

## Consistency

During `phlo backup create`, every running service except `postgres` is stopped, so writers cannot change data between parts. PostgreSQL stays up for the dumps and is stopped while volumes are archived. Exactly the services that were running are started again with `docker compose start` when the backup finishes, including when it fails. Expect a short outage of the stack for the length of the backup.

A per-project lock at `.phlo/backup.lock` stops two backups or restores of one project running at once.

## Backup set layout

```text
.phlo/backups/<YYYYMMDDTHHMMSSZ-xxxxxx>/
  manifest.json
  postgres/globals.sql
  postgres/<database>.dump
  volumes/<volume>.tar.gz
  project/files.tar.gz
```

The set is written to a hidden `.<id>.partial` directory and renamed into place only after every part succeeds, so an interrupted backup never looks complete. Directories are mode `0700` and files `0600`, because the set holds secrets. `--target` writes the set under another directory instead.

`manifest.json` records the format (`phlo-backup`, version `1`), backup id, creation time, reason, Compose project name, installed Phlo package versions, the image of every service, the services that were running, per-part evidence (row counts per table, volume content digests, captured paths) and the size and SHA-256 of every file.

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
6. Reconcile: exact row counts for every table, volume content digests and file digests must match the manifest.
7. Recreate the services that were running with `docker compose up -d --wait`, so they read the restored secrets. With `--no-restart`, leave the stack stopped.

Restore is in place. PostgreSQL ends up holding exactly the backed-up databases, so a database created after the backup is dropped. A volume or project path that was absent at backup time is emptied or removed. A volume or path that the backup does not know about, for example from a service added later, is left alone.

If any step fails, services are left stopped and the error says so. Run the same restore again after fixing the cause; each run replaces everything from the set. If reconciliation finds a mismatch, the restore fails and PostgreSQL is stopped.

The PostgreSQL dumps are logical, so a set restores onto the same or a newer PostgreSQL major version. Volume archives are byte copies, so restore them with the same object-store image the backup recorded.

## Off-host copies

Sets are stored inside the project by default. Copy each set, for example with `rsync -a .phlo/backups/<id> <remote>`, to storage that does not share the host's disk, and run `phlo backup verify <path>` on the copy. `phlo restore <path> --confirm <id>` restores directly from a copied set.

## S3 destination (opt-in)

With a `backup.remote` block in `phlo.yaml` (see [configuration](configuration.md#backupremoteconfig)), `phlo backup create` also uploads the finished set to the bucket. Without it nothing changes: no network access, no extra files. The code is [`phlo.backup.remote`](../../src/phlo/backup/remote.py).

- One object per file under `<prefix>/<backup id>/`, `manifest.json` last. A set without a manifest is an interrupted upload and is not listed.
- `encryption` sends the server-side encryption header on every upload and the upload then reads the manifest object back; if the store does not report encryption, Phlo warns. `sse-s3` works on AWS S3 and on MinIO with a KMS key configured (`MINIO_KMS_SECRET_KEY`); a store with no key rejects the upload and Phlo says so. `sse-kms` needs `key_id` and an `https` endpoint.
- `object_lock` creates a missing bucket with object lock enabled, sets its default retention, and sets retention on every uploaded object. Object lock can be turned on only when a bucket is created. If the bucket already exists without it, Phlo warns, explains the fix (create a new bucket with object lock and point `bucket` at it) and uploads without retention. It never creates a different bucket for you and never refuses.
- Pointing the endpoint at the project's own MinIO, or at this host, is allowed; Phlo warns that the backup shares the machine with the data.
- Phlo never deletes or prunes remote sets, so retention cannot make an operation fail. Delete a set yourself once its retention has passed.
- A failed upload leaves the local set in place and exits non-zero; `phlo backup push <id>` retries it.

## Used by upgrades

`phlo upgrade` takes a backup with `create_backup` before it changes anything, and its rollback restores that set with `restore_backup(..., restart=False)` before starting the previous stack.

## Tests

- [Engine tests](../../tests/operations/test_lakehouse_backup.py) and [CLI tests](../../tests/cli/test_backup_cli.py).
- The [recovery drill](../../scripts/recovery_drill.py) seeds an Iceberg table and run evidence on a real stack, backs it up, wipes the stack and its secrets, restores, and checks the rows, objects, secrets and evidence.
- The release golden path backs up, wipes and restores a fresh project.
