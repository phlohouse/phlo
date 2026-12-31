# What an upgrade does

This page describes each step of `phlo upgrade`, how to run the steps by hand, and how a package takes part. To upgrade a project, follow [Upgrade phlo](../guides/upgrade-phlo.md).

## What apply does

1. Refuses if the plan has blockers or `pyproject.toml`, `uv.lock`, `phlo.yaml` or the generated files changed since it was made.
2. Counts the rows of every Iceberg table through Trino and takes a whole-lakehouse backup with [`phlo backup create`](../guides/back-up-and-restore.md). The backup leaves the services stopped, so nothing can write after it. A failure here changes nothing, and starts them again.
3. Takes the stack down with the old release's `phlo services stop`.
4. Writes the planned `uv.lock` and installs it with `uv sync --frozen`.
5. Rewrites `phlo.yaml` to the new release's format, as shown in the plan (`phlo migrate config --write`).
6. Applies the reviewed generated-file plan (the same `phlo services upgrade` described below).
7. When the release moves PostgreSQL to a new major version, keeps a copy of the old data directory, starts the new server on an empty one and loads every database from the backup taken in step 2, then checks row counts. See [Service image upgrades](#service-image-upgrades).
8. Runs data migrations, each with its service and writers stopped.
9. Starts the stack with the new release's `phlo services start`, which pulls or builds the new images.
10. Waits for every service that was running to be healthy and checks that no table is missing or has fewer rows than before. More rows are loads that ran while the stack was up.

A stack that was stopped before the upgrade is started for steps 8 to 10 and stopped again afterwards.

## Service image upgrades

A release can move the stack's storage services to new images. Apply handles the ones it can do safely and the plan blocks the rest:

| Service | Change | What apply does |
| --- | --- | --- |
| PostgreSQL | Same major version (18.4 to 18.5) | Switches the image; minor releases read the same data directory. |
| PostgreSQL | Newer major version (18 to 19) | The new server cannot read the old data directory. Apply copies it to a volume named `<volume>-before-<backup id>`, removes the original, starts the new server on an empty one, restores every database from the upgrade's backup and compares row counts. |
| PostgreSQL | Older version, or a tag without a version | Blocks the plan. |
| Nessie | 0.61.0 or newer to the same or a newer release | Switches the image while the stack is stopped. Nessie reads repositories written by those releases. Its data lives in PostgreSQL, so it is in the backup. |
| Nessie | From before 0.61.0, or to an older release | Blocks the plan; follow Nessie's server upgrade notes. |
| RustFS | Newer release of the same major version (1.0 to 1.1) | Switches the image; the objects stay in place. |
| RustFS | Newer major version, or an older release | Blocks the plan; follow RustFS's upgrade notes. |
| MinIO | Any image change | Blocks the plan; run `phlo minio migrate-image` first. |

Rolling back a PostgreSQL major upgrade removes the new data directory, lets the previous server initialise an empty one and restores the same backup into it. The `-before-` volume is kept either way. Delete it with `docker volume rm` once you no longer need it. `phlo services upgrade` on its own refuses a PostgreSQL major change, because only `phlo upgrade` takes the backup it restores from. The design is in [ADR 0074](../architecture/decisions/0074-postgres-major-and-nessie-image-upgrades.md).

## Provider data migrations

A provider package that changes how it stores data ships an `UpgradeMigration` under the `phlo.upgrade_migrations` entry point:

```toml
[project.entry-points."phlo.upgrade_migrations"]
my-provider = "my_provider.upgrade_migrations:UPGRADE_MIGRATIONS"
```

```python
from phlo.upgrade.migrations import UpgradeMigration

UPGRADE_MIGRATIONS = (
    UpgradeMigration(
        id="my-provider.002-add-index",
        service="my-service",
        description="add the lookup index",
        check=("my-tool", "migrate", "--check"),  # exit 0 compatible, 1 required
        apply=("my-tool", "migrate", "--apply"),
        stop=("my-writer",),
    ),
)
```

Apply runs the commands in one-off containers of `service` (`compose run --rm --no-deps`) while that service and the `stop` services are stopped, and re-checks after applying. A migration without `check` must be idempotent; it runs on every upgrade. Migrations for services that are not running are skipped. Migrations need no down step: rollback restores the backup.

## Data moved onto volumes

A release that moves a service's data from inside its container onto a named volume registers a `DataAdoption` under the `phlo.upgrade_adoptions` entry point. Before apply takes the old stack down, it stops that service, copies `path` out of the existing container into the new Compose volume, and keeps owners and modes. It finds the container whether it is running or stopped, and copies the path even when an anonymous volume or bind mount holds it. It changes nothing once the volume exists or when the service has no container. A copy that fails or times out removes the half-filled volume, so the next attempt starts again.

```python
from phlo.upgrade.migrations import DataAdoption

DATA_ADOPTIONS = (
    DataAdoption(
        id="phlo-openmetadata.mysql-data",
        service="openmetadata-mysql",
        path="/var/lib/mysql",
        volume="openmetadata-mysql-data",
        description="the OpenMetadata catalog database",
    ),
)
```

OpenMetadata uses this: its catalogue database and search index now live on the `openmetadata-mysql-data` and `openmetadata-elasticsearch-data` volumes, so they survive `phlo services stop`, upgrades and restores, and lakehouse backups copy them. The pre-upgrade backup of a project that kept them inside containers cannot include them. If such an upgrade rolls back, the old release starts with an empty catalogue, but the copied data stays on the volumes and the next upgrade uses it.

## Run the steps by hand

`phlo upgrade` does all of the following for you. Use these commands only when you cannot use it.

## Prepare the package set

1. Record the installed package set and retain the current lock file.

   ```bash
   uv pip freeze > phlo-packages.before.txt
   cp uv.lock uv.lock.before
   ```

2. Change the phlo package constraints in `pyproject.toml` as one reviewed set. The root extras define the intended bundles: `defaults` contains a lake on Dagster, `core-services` contains the service core, and `runtime` contains runtime libraries. `observe` and `openmetadata` are opt-in. Do not derive support from installability; check [`registry/support/v1.json`](../../registry/support/v1.json).

3. Resolve and install through the project's normal locked workflow.

   ```bash
   uv lock
   uv sync --locked
   ```

Keep `uv.lock.before`, the old environment or images, and the pre-upgrade data backup until all verification passes. Updating one phlo package independently can leave entry points, service images, and provider contracts on different versions.

## Review generated-stack changes

Take and verify a `phlo backup create` set before any storage migration. Do not use `services init --force` to upgrade an existing project.

```bash
uv run phlo services upgrade --dry-run --output upgrade-plan.json
```

Inspect `upgrade-plan.json` privately. It contains the exact candidate file contents, source and installed distribution versions, old and candidate images, input hashes, conflicts, new companions, and dependency restart order. The console omits candidate contents because project replacements can contain credentials. Do not commit the plan or backups.

Fresh generation records `.phlo/upgrade-baseline.json`. A file changes automatically only if it still matches that baseline, is absent, or already matches the candidate. Directly edited or unknown generated files conflict. Move custom Trino or Dagster configuration into the declared `phlo.yaml` service-file overrides, or reconcile it manually before replanning. Personal Compose layers, credentials, named storage volumes, and unrelated provider files remain in place. The command does not delete obsolete files or run Git commands.

For projects generated before baseline recording, supply a pristine project generated by the previous release with the same configuration:

```bash
uv run phlo services upgrade --previous-generated /private/previous-project \
  --dry-run --output upgrade-plan.json
```

Do not point this option at the customised live project. An unavailable previous baseline leaves differences as conflicts rather than authorising replacement. Keep the same `--previous-generated` and `--production` options for plan and apply.

To activate development Observatory on a legacy project, first configure the actual environment-to-provider bindings in `phlo.yaml`. Add `--observatory-dev` to both plan and apply. The plan includes the proposed project configuration, role/policy files and generated services for review; planning does not modify the project. Existing authentication, authorisation files and customised environment bindings are preserved or reported as conflicts, never replaced by an inferred development identity. This explicit loopback-only development activation is not production browser authentication. Apply refuses non-loopback API/UI bindings; `--publish-all-interfaces` accepts them with a warning that anyone on the network is signed in as the local dev user. An explicit `--observatory-dev` in a non-development `PHLO_ENVIRONMENT` also proceeds with a warning, while the automatic sign-in stays development-only.

A development stack without sign-in keeps running without it. To move it to the local sign-in, add `--auth` to both plan and apply: the plan adds `oauth2-proxy`, `dex` and `gateway`, switches `phlo.yaml` to `jwt` authentication, and gives the local account the roles `dev_user` had. The policies are kept as they are. Files you edited after they were generated are reported for manual review instead.

If the plan reports a MinIO image migration, use the existing provider command:

```bash
uv run phlo minio migrate-image
# After a verified object backup and writer pause:
uv run phlo minio migrate-image --apply
```

The migration records its rewrite of `.phlo/docker-compose.yml` in `.phlo/upgrade-rewrites.json` (digests only), so the next plan still treats that file as generated output, with either the recorded baseline or `--previous-generated`. A Compose file you had already edited still conflicts. Applying an upgrade folds the record into the new baseline and removes it. Verify existing object reads and credentials, then generate a new upgrade plan. Other storage-image changes require a provider-supported migration and data validation before replanning. Container health alone does not prove storage-format compatibility.

After reviewing the concrete plan, apply with its printed token:

```bash
uv run phlo services upgrade --apply upgrade-plan.json --confirm <plan-token>
```

Apply refuses changed inputs, changed templates, storage migration blockers, and conflicts. It resolves candidate Compose with the installed container backend and existing personal layers before mutation. It saves private originals and file modes under `.phlo/upgrade-backups/<plan-token>/` before replacing files. Repeating a successful apply checks the saved receipt and current inputs and outputs, then returns without changing files. On platforms without POSIX private-file guarantees, apply and private plan output refuse unless you explicitly pass `--allow-insecure`; this option does not claim Windows ACL protection.

### Repair empty legacy API binds explicitly

Older Docker startup can leave empty `.phlo/audit`, `.phlo/state` or `.phlo/observatory` directories owned by root. The generated non-root API then cannot write its audit or state files. A normal plan reports the ownership blocker rather than authorising a permission change.

Stop the project's API before reviewing this opt-in Linux repair:

```bash
uv run phlo services upgrade --repair-empty-api-binds --dry-run --output upgrade-plan.json
uv run phlo services upgrade --repair-empty-api-binds --apply upgrade-plan.json --confirm <plan-token>
```

The private plan records each default bind's device, inode, original root ownership and 0755 mode, target operator UID/GID, and the locally installed API helper's immutable image ID. Apply retains the bind and directory inode and changes only ownership. It does not chmod, recursively chown, copy, delete or relocate data. The helper has no network, a read-only root filesystem and only the ownership capability. It refuses symlinks, replaced identities, running API writers, non-empty directories and different modes. It never repairs custom mounts. A non-empty or custom ownership problem requires operator reconciliation, not this repair. No image is pulled automatically.

Original ownership metadata is saved in the private plan before mutation. An ordinary file-write failure restores the completed ownership repairs as well as generated files. After a crash or failed rollback, stop writers and compare directory identity and contents with the saved plan before restoring ownership; never apply ownership recursively or to a replacement directory. Retain the private recovery journal until verification passes.

Inspect the resolved Compose configuration before restarting in the reported dependency order. Complete the provider's data checks and the installed-consumer Observatory acceptance journey before discarding backups.

### Check the metadata database schema separately

Generated-file apply does not inspect a database or authorise schema changes. phlo's own tables in the stack's Postgres database (run evidence, problems, query usage, lineage, operation controls, settings and so on) are versioned per component in the `phlo.metadata_schema_migrations` ledger ([ADR 0072](../architecture/decisions/0072-versioned-metadata-schema-migrations.md)). `phlo upgrade apply` brings them up to date for you, with writers stopped and after a backup. When you upgraded the packages some other way, check and apply from the project directory:

```bash
uv run phlo migrate database status
uv run phlo migrate database apply
```

`status` reports each component's recorded version against the installed release. It exits 1 only when a step needs writers stopped (`migration-required`); `pending` means only additive steps remain, which each service applies itself when it first connects. `apply` takes a lakehouse backup, stops the stack, applies every pending step in one transaction with only Postgres running, and starts what was running before. Services apply additive steps themselves when they start; a step that rewrites data or constraints only runs through `apply`, and a service refuses to start until it has. A database migrated by a newer release, or a recorded step whose SQL differs from the installed one, is refused rather than served. Going back is `phlo upgrade rollback`, which restores the pre-upgrade backup; there are no down migrations.

### Recover generated files

An ordinary replacement failure restores the original files and modes, and any completed opt-in ownership repairs. Keep the failure report and private backup directory. No services are restarted and no provider data migrations run inside this transaction; only explicit empty-bind repairs invoke a networkless helper.

After a process crash, do not remove `.phlo/upgrade.lock` and retry blindly. Compare the saved `plan.json` with current files. Restore each replaced file from the matching relative path in the backup, restore its mode from `original-modes.json`, and remove only files recorded as newly created. Restore the saved `.phlo/upgrade-baseline.json` too, or remove it if the original mode record is null. Do not copy the backup tree over the project wholesale. After confirming recovery and that no upgrade process is running, remove the empty lock directory and create a new plan. These steps recover generated files only, not provider data.

## Migrate project configuration

`phlo.yaml` records its format in `format_version`; a file without one is format 1. When a release removes or renames a key, it moves the format on and ships a rewrite. `phlo upgrade apply` runs it for you. For a project whose packages were upgraded another way, run it yourself:

```bash
uv run phlo migrate config           # show the diff; exits 1 when a rewrite is pending
uv run phlo migrate config --write   # rewrite phlo.yaml, keeping the old file under .phlo/config-backups/
```

The rewrite edits the file in place, so comments and layout stay. Each edit is checked: the rewritten file must parse to exactly what the step specifies, or the command names the change to make by hand and writes nothing. Until the file is rewritten, commands that read `phlo.yaml` refuse it and name the command. A file in a format newer than the installed release is refused too.

| Format | First written by | Change |
| --- | --- | --- |
| 2 | the release after 0.19.0 | `regulated_mode` is renamed to `regulated` (or dropped when both hold the same value). |

The design is in [ADR 0073](../architecture/decisions/0073-versioned-phlo-yaml-formats.md).

### Add the default infrastructure section

`phlo config upgrade` adds the default `infrastructure` section to `phlo.yaml`. It is optional and not a format change. If that section exists, the command refuses unless `--force` replaces it. It re-writes the file from the parsed YAML, so comments are lost; keep a copy first.

```bash
cp phlo.yaml phlo.yaml.before
uv run phlo config upgrade --plan-only
uv run phlo config upgrade
uv run phlo config validate
```

## Migrate data and code

Data migration specifications are independent of `phlo services upgrade`. Validate and dry-run each reviewed spec before authorising a write:

```bash
uv run phlo migrate list
uv run phlo migrate validate <migration.yaml>
uv run phlo migrate run <migration.yaml> --dry-run
uv run phlo migrate run <migration.yaml>
uv run phlo migrate status
```

The dated decorator codemod reports changes by default. Gate or inspect it, then write:

```bash
uv run phlo migrate decorators-2026-05 . --check
uv run phlo migrate decorators-2026-05 . --diff
uv run phlo migrate decorators-2026-05 . --write
```

The write forms require mutation authorisation. The migration CLI contract is in [`migrate.py`](../../src/phlo/cli/commands/migrate.py).

## Verify and choose recovery action

Require all of these before discarding the old package set or backup:

- `uv sync --locked` completes from the committed lock;
- `phlo config validate` succeeds;
- applicable migration dry-runs and tests pass;
- `phlo services status` reports the selected services healthy after a real package deployment.

The rollback-safe point is before data or provider migrations begin: retain the old lock and images and a verified `phlo backup` set. To roll back, reinstall the old package set and images, then run `phlo restore <backup-id> --confirm <backup-id>`.
