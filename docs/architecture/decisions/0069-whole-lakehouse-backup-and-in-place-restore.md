# ADR 0069: Whole-lakehouse backup and in-place restore

## Status

Accepted (2026-12-02). Supersedes sections 3, 4 and 5 of [ADR 0049](0049-v1-continuity-and-upgrade-contract.md).

- Decision owner: Phlo project maintainers

## Context

ADR 0049 defined backup through four provider contributors (PostgreSQL, Nessie, MinIO, Iceberg). In practice that set could not recover a lakehouse:

- PostgreSQL dumped one configured database. Dagster, Observatory, Nessie's JDBC store and any database an added service created were missing, and so were roles.
- Nessie and Iceberg contributed inventories, not data.
- Generated secrets, environment layers and bind-mounted project state (notebooks, Observatory and Nessie state directories) were excluded, although the volumes cannot be opened without the matching passwords.
- The default quiesce hook recorded `quiesced: true` without stopping anything.
- Restore and upgrade apply only wrote files under an empty fixture target and required `--fixture-substrate`.

Operators therefore had no supported way to recover a lakehouse, and v1 requires one. Upgrades also need a backup they can roll back to, driven from the files of whichever version is installed.

## Decision

1. **One engine, driven by the project's own files.** `phlo.backup` resolves every service in every profile with `docker compose config` on the project's `.phlo` files. It uses no plugin discovery or service registry, so it works the same from a rolled-back file set and covers services added with `phlo services add` without new code.
2. **Capture all state, including secrets.** A set holds PostgreSQL roles plus a `pg_dump -Fc` of every database, a byte-exact archive of every other named volume, and the project's secrets, environment layers and read-write bind mounts inside the project. Generated files that `phlo services init` recreates, logs and the backups themselves are excluded. Symlinked state paths fail the backup.
3. **Quiesce for real.** Every running service except PostgreSQL is stopped during backup and exactly those services are started again afterwards, whether the backup succeeds or fails. A brief stack pause is accepted in exchange for one consistent instant.
4. **Restore in place, confirmed by id.** `phlo restore <id>` describes what it would replace. `--confirm <id>` verifies the set, stops the stack, replaces files, volumes and databases, reconciles exact row counts and content digests against the manifest, and recreates the previously running services so they read the restored secrets. Any failure leaves services stopped and says so; the same restore can be run again.
5. **Fail closed.** No partial set is ever renamed into place. A set that fails verification is not restored. A reconciliation mismatch fails the restore. Sets are private (`0700`/`0600`) because they contain secrets.
6. **Retire the fixture continuity surface.** `phlo operations backup|restore|upgrade`, the provider continuity contributors and the `backup_contributor` capability family are removed. Guarded maintenance and its operation journal (ADR 0049 sections 1, 2 and 6) remain.
7. **Python API for upgrades.** `create_backup`, `verify_backup` and `restore_backup(..., restart=False)` are the interface `phlo upgrade` uses to back up before applying and to roll back.

## Consequences

- A fresh `phlo init` project can be backed up and restored with two commands and no configuration.
- Backups pause the stack. Online, point-in-time or incremental backup is not provided.
- PostgreSQL restores across the same or newer major versions because dumps are logical. Volume archives are byte copies and must be restored with a compatible image.
- Sets are stored in the project by default; operators copy them off the host.
- Release evidence demonstrates backup creation, verification and wipe-and-restore instead of fixture upgrade and restore.

## Alternatives considered

- **Keep provider contributors and add the missing ones.** Rejected: every added service would need a contributor, and contributors depend on installed plugins, which an upgrade rollback cannot rely on.
- **Object-level MinIO copy through `mc mirror`.** Rejected: a volume archive also keeps users, policies and bucket configuration, and needs no credentials.
- **Restore to a new target only.** Rejected: operators need to recover the running lakehouse; a disposable copy can still be restored by copying the project first.

## Related

- [Backup and restore reference](../../reference/backup-and-restore.md)
- [Back up and restore a lakehouse](../../guides/back-up-and-restore.md)
