# Back up and restore a lakehouse

Use this runbook to back up a whole Phlo lakehouse and restore it in place. It works in any project made by `phlo init` and `phlo services init`, with no extra setup. The [backup and restore reference](../reference/backup-and-restore.md) lists exactly what is captured.

## Before you start

- Run the commands from the project root.
- Docker (or Podman) must be running. The stack itself can be running or stopped.
- Expect the stack to pause while the backup runs: every service except PostgreSQL is stopped and then started again.

## 1. Create a backup

```bash
phlo backup create --reason "before schema change"
```

The command prints the backup id, for example `20261202T215903Z-5216c0`, and the restore command for it. The set is written to `.phlo/backups/<id>/`.

## 2. Verify it

```bash
phlo backup verify <backup-id>
```

Verification checks the manifest and the SHA-256 of every file. Copy the set off the host, for example with `rsync -a .phlo/backups/<backup-id> <remote>/`, and verify the copy there too. The set contains your generated secrets. Store it like a secret. In a project that encrypts them with `phlo secrets encrypt`, the set holds only the encrypted `.phlo/secrets.sops.env`, but it still holds the data, so store it carefully. Restoring on another machine needs the project's age key there; see [Manage secrets](manage-secrets.md).

## 3. See what a restore would replace

```bash
phlo restore <backup-id>
```

Without `--confirm` the command only verifies the set and lists the databases, volumes and project paths it would replace, followed by the exact command to run.

## 4. Restore

```bash
phlo restore <backup-id> --confirm <backup-id>
```

The restore stops the stack, replaces secrets, project state, volumes and every PostgreSQL database, checks row counts and digests against the backup, and then recreates the services that were running. Add `--no-restart` to leave the stack stopped.

To restore a copied set, pass its path instead of the id:

```bash
phlo restore /path/to/<backup-id> --confirm <backup-id>
```

## If a restore fails

The services stay stopped and the error names the step that failed. Fix the cause, for example free disk space, and run the same restore command again. Each run replaces everything from the backup, so a repeated run is safe.

## Automate it

`phlo backup create --json` and `phlo restore ... --json` print a JSON result with `status` `success`, so a scheduler can run nightly backups and alert on failure. Prune old sets under `.phlo/backups/` after their off-host copies are verified.
