# Upgrade Phlo

`phlo upgrade` moves a lakehouse to a newer Phlo release in place: packages, generated service files, service images and data migrations, behind a backup, with automatic rollback if anything fails. Run it from the project directory. The design is in [ADR 0070](../architecture/decisions/0070-in-place-lakehouse-upgrade.md).

## Upgrade a lakehouse

1. Review the upgrade. Nothing changes.

   ```bash
   uv run phlo upgrade plan            # the latest release
   uv run phlo upgrade plan --to 0.20.0
   ```

   The plan lists every Phlo package and image that changes, the `phlo.yaml` rewrite (with its diff) when the release changed the file's format, the generated files it will replace, the services it will restart and the data migrations it will check. It ends with the command to apply it.

   A project on a release older than `phlo upgrade` has no such command yet. Run the newest release's CLI for this one upgrade instead:

   ```bash
   uvx --from 'phlo[defaults]' phlo upgrade plan
   ```

2. Apply it.

   ```bash
   uv run phlo upgrade apply <token>
   ```

   Apply takes a few minutes. The stack is down while packages, files and images change.

3. Check it, and go back if you need to.

   ```bash
   uv run phlo upgrade status
   uv run phlo upgrade rollback <token> --confirm <token>
   ```

   Rollback restores the pre-upgrade backup, so it discards anything written after the upgrade began.

### Which releases you can upgrade from

A release is tested upgrading from each of the two release lines before it, so `0.20.x` upgrades straight from `0.19.x` or `0.18.x`. From an older release, `phlo upgrade plan` blocks and names a release to step through first:

```bash
uv run phlo upgrade plan --to '0.19.*'
```

Apply that, then plan again. `--allow-untested-path` goes straight to the target anyway; the plan records that you chose an untested path. The [stability policy](../reference/stability-policy.md#which-releases-you-can-upgrade-from) has the full rule, including major versions.

Releases before 0.19.0 did not record which service files they generated. For such a project, the plan first has the installed release render its service files again from `phlo.yaml`, then reviews each file against that render, so only files you really edited count as conflicts. A plan can also name a step you must take first, such as `phlo minio migrate-image --apply` for a 0.18.x MinIO image. Take it with the release you are upgrading to, so it records the service files it rewrites, then plan again:

```bash
uvx --from 'phlo[defaults]==0.20.0' phlo minio migrate-image --apply
```

`phlo upgrade` always runs as the target release from an isolated `uv tool run` environment. When you start it from the project's environment it re-runs itself that way, because apply replaces the project's `.venv`. It needs `uv` on `PATH` and a project locked with `uv.lock`; run `uv sync` first if the project has no lock.

### What apply does

1. Refuses if the plan has blockers or `pyproject.toml`, `uv.lock`, `phlo.yaml` or the generated files changed since it was made.
2. Counts the rows of every Iceberg table through Trino and takes a whole-lakehouse backup with [`phlo backup create`](back-up-and-restore.md). A failure here changes nothing.
3. Stops the stack with the old release's `phlo services stop`.
4. Writes the planned `uv.lock` and installs it with `uv sync --frozen`.
5. Rewrites `phlo.yaml` to the new release's format, as shown in the plan (`phlo migrate config --write`).
6. Applies the reviewed generated-file plan (the same `phlo services upgrade` described below).
7. When the release moves PostgreSQL to a new major version, keeps a copy of the old data directory, starts the new server on an empty one and loads every database from the backup taken in step 2, then checks row counts. See [Service image upgrades](#service-image-upgrades).
8. Runs data migrations, each with its service and writers stopped.
9. Starts the stack with the new release's `phlo services start`, which pulls or builds the new images.
10. Waits for every service that was running to be healthy and checks that every table has the same row count as before.

A stack that was stopped before the upgrade is started for steps 8 to 10 and stopped again afterwards.

### Service image upgrades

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

### If something goes wrong

If any step after the backup fails, apply rolls back on its own: it stops the stack, puts back `pyproject.toml`, `uv.lock`, `phlo.yaml` and the generated files, reinstalls the old packages, restores the backup and starts the old stack with the old release, then checks health and row counts again. The error names the step that failed. Fix the cause and apply the same plan again.

Pass `--no-rollback` to leave a failed upgrade in place for diagnosis, then run `phlo upgrade rollback`. If the rollback itself fails, the error names the backup and the file snapshot under `.phlo/upgrades/<token>/`; both are intact, and `phlo upgrade rollback` can be run again once the cause is fixed. Only one upgrade or rollback runs at a time.

Plans, journals, file snapshots and backups are kept after a successful upgrade. Delete old backups under `.phlo/backups/` when you no longer need them.

### Provider data migrations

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

### Data moved onto volumes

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

OpenMetadata uses this: its catalog database and search index now live on the `openmetadata-mysql-data` and `openmetadata-elasticsearch-data` volumes, so they survive `phlo services stop`, upgrades and restores, and lakehouse backups copy them. The pre-upgrade backup of a project that kept them inside containers cannot include them. If such an upgrade rolls back, the old release starts with an empty catalog, but the copied data stays on the volumes and the next upgrade uses it.

## Manual upgrade steps

The rest of this guide covers the individual commands `phlo upgrade` uses, for upgrades you need to run by hand.

## Prepare the package set

1. Record the installed package set and retain the current lock file.

   ```bash
   uv pip freeze > phlo-packages.before.txt
   cp uv.lock uv.lock.before
   ```

2. Change the Phlo package constraints in `pyproject.toml` as one reviewed set. The root extras define the intended bundles: `defaults` contains the supported default stack, `core-services` contains the service core, and `runtime` contains runtime libraries. `observe` and `openmetadata` are opt-in. Do not derive support from installability; check [`registry/support/v1.json`](../../registry/support/v1.json).

3. Resolve and install through the project's normal locked workflow.

   ```bash
   uv lock
   uv sync --locked
   ```

Keep `uv.lock.before`, the old environment or images, and the pre-upgrade data backup until all verification passes. Updating one Phlo package independently can leave entry points, service images, and provider contracts on different versions.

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

Generated-file apply does not inspect a database or authorise schema changes. Phlo's own tables in the stack's Postgres database (run evidence, incidents, query usage, lineage, operation controls, settings and so on) are versioned per component in the `phlo.metadata_schema_migrations` ledger ([ADR 0072](../architecture/decisions/0072-versioned-metadata-schema-migrations.md)). `phlo upgrade apply` brings them up to date for you, with writers stopped and after a backup. When you upgraded the packages some other way, check and apply from the project directory:

```bash
uv run phlo migrate database status
uv run phlo migrate database apply
```

`status` reports each component's recorded version against the installed release. It exits 1 only when a step needs writers stopped (`migration-required`); `pending` means only additive steps remain, which each service applies itself when it first connects. `apply` takes a lakehouse backup, stops the stack, applies every pending step in one transaction with only Postgres running, and starts what was running before. Services apply additive steps themselves when they start; a step that rewrites data or constraints only runs through `apply`, and a service refuses to start until it has. A database migrated by a newer release, or a recorded step whose SQL differs from the installed one, is refused rather than served. Going back is `phlo upgrade rollback`, which restores the pre-upgrade backup; there are no down migrations.

### Recover generated files

An ordinary replacement failure restores the original files and modes, and any completed opt-in ownership repairs. Keep the failure report and private backup directory. No services are restarted and no provider data migrations run inside this transaction; only explicit empty-bind repairs invoke a networkless helper.

After a process crash, do not remove `.phlo/upgrade.lock` and retry blindly. Compare the saved `plan.json` with current files. Restore each replaced file from the matching relative path in the backup, restore its mode from `original-modes.json`, and remove only files recorded as newly created. Restore the saved `.phlo/upgrade-baseline.json` too, or remove it if the original mode record is null. Do not copy the backup tree over the project wholesale. After confirming recovery and that no upgrade process is running, remove the empty lock directory and create a new plan. These steps recover generated files only, not provider data.

## Installed Observatory acceptance

The exact-BOM runner requires `observatory_fresh_install`, `observatory_retained_upgrade`, `lakehouse_upgrade_rollback` and `lakehouse_upgrade_skip_release` for both artifact and deployment evidence. The release build runs them on separate runners beside the core journey and merges the five evidence bundles before validating them. `lakehouse_upgrade_rollback` creates a project with the previous release, upgrades it to the candidate with `phlo upgrade plan` and `apply`, writes to it, then runs `phlo upgrade rollback` and checks that the previous packages, images and rows are back. `lakehouse_upgrade_skip_release` does the same from the release before the previous one (`--skip-release-candidate-bom`), which is the skip-release path the [stability policy](../reference/stability-policy.md#which-releases-you-can-upgrade-from) promises. Missing candidate or previous BOMs, unavailable tooling, activation conflicts, private-mount access failures and unverified preview enforcement fail acceptance. Source tests, locally built packages, and synthetic driver pages cannot replace released-candidate qualification.

The runner accepts a separate immutable previous release BOM:

```bash
python scripts/release_golden_path.py \
  --candidate-bom /private/candidate/bom.json \
  --previous-candidate-bom /private/previous/bom.json \
  --evidence-output /private/results/evidence.json
```

Use only disposable resources and approved artifacts. This command is not a publication, deployment or manual qualification-dispatch authorisation. It reuses existing BOM validation, isolated wheel installation and image-digest pinning. It adds no publication trust mechanism and executes no release workflow dispatch.

The existing artifact-acceptance workflow takes explicit `previous_candidate_sha` and `previous_stage_run` inputs. It authenticates both producers with the existing provenance collector and passes both immutable BOM paths to this runner. Neither an implicit latest release nor the current candidate is an acceptable previous input.

The driver scaffolds the installed CSV project template so that Dagster has a real asset job. The project directory and explicit Compose identity must match. It generates the previous services through their real `services init --profile api --no-dev` contract, not a nonexistent previous `--observatory-dev` flag. Before candidate activation it retains pristine previous-generation files for that configuration and installed distribution metadata. It discovers the actual previous Dagster location and Nessie ref, validates an explicit legacy binding, then plans and applies `services upgrade --observatory-dev` twice. Existing incompatible bindings or authentication fail for review; the driver does not overwrite them or invent provider targets.

Before a transition, the driver pauses API and Dagster writers and creates a private PostgreSQL archive. It restores the archive into a separate disposable database and compares every application table's row count and sorted-row digest with the retained database. It drops only the disposable restore database. An archive listing alone is not restore verification. After reviewed file apply, it delegates additive bootstrap of previously unused incident and usage stores to the installed API's existing startup owners, while writers remain stopped. It then delegates required migration 004 to the installed API's explicit `--apply --backup-confirmed` command and rechecks compatibility. It does not issue schema-patching SQL. Other storage-image migrations stop for their existing provider command, including the MinIO migration above. The database restore check does not back up object storage or authorise other provider migrations.

Both journeys use ordinary installed `services start`, with exact BOM image pins and disabled build fallbacks. They check real typed data, 251 Nessie namespace commits, legacy and correctly scoped Dagster records, all six UI routes, asynchronous branch detail and comparison, two actual browser pagination clicks, public read-query results, denial, readiness and outage/restart recovery. Query assertions compare complete headers, rows and cells. API credentials mount only `api-secrets/`; server keys remain separate. A networkless image-pinned initializer copies private API inputs to a named volume owned by the actual API UID without changing the host inputs. Before enabling enforcement assertions, the driver observes the live API process and replica count and Trino limits, TLS, authenticated reads and write/session denial.

The database-outage check requires both incident and query-usage storage to report `unavailable` or `degraded` with `backend_unavailable`; configured preview is not an outage. If the database-backed identity gate fails closed first, the driver checks the installed storage readiness function read-only inside the unchanged API container and records this distinction. Public readiness and scoped overview must recover before restart verification; the API container identity must remain unchanged during the outage.

The authenticated journey uses a disposable pinned Keycloak, a real password form, the BOM-pinned oauth2-proxy and a trusted temporary CA, without a bearer-header login or TLS bypass. It requires independently verified API identity and canonical viewer role, a real denied environment, admin denial, logout and forged-header/no-token denial. Authenticated ordinary startup must retain `verification_required` and `browser_login_verified=false`, not claim that startup itself proved browser login.

Screenshots remain beside the evidence output. CLI/provider output is captured, not inherited by CI. Failure retains private temporary projects, backups and diagnostic logs; do not upload those directories because they contain credentials. Successful synthetic tests prove the driver's checks only. The observations below do not qualify an exact candidate/previous artifact pair or native Windows Docker/browser execution.

### Criterion matrix and remaining release inputs

The following observations were made on Linux against isolated resources on 20 October 2026. The previous artifacts are the published `v0.18.0` wheels and digest-pinned images for [source commit ee59cf5](https://github.com/phlohouse/phlo/commit/ee59cf542a4c6b71429fd7fe9e974480e27e88d3). Their verified canonical BOM digest is `a4c669f0549e19c3eaf86d12ba1bbd54e22bb3bde41aab0bdac3e5704853af7f`. Local packaged-code checks used normally built wheels and API/UI images from frozen source revisions, without source mounts or patched old images. API/UI packages and images came from [frozen revision 577e8b0](https://github.com/phlohouse/phlo/commit/577e8b0e19c1eb365d20e81f2623f97c90745d5e); the retained operator wheel came from [revision a149d98](https://github.com/phlohouse/phlo/commit/a149d98e8ceaf164ab1f88d2723fe14ec03af824), which added the reviewed empty-bind repair. The Dagster image remained the published previous image. These local and mixed-artifact observations are not candidate qualification.

| Criterion | Observed evidence | Still required |
| --- | --- | --- |
| #1130: review distributions, templates, images, overrides, migrations, companions and restart order | Real previous-generated files produced a reviewable source plan. Separate installed CLI processes produced the same plan across hash seeds and preserved all `.phlo` file hashes. Deterministic restart ordering has a failing-before/passing-after regression. Automatic native Windows CI passed installed planning, deterministic output and private-file refusal/explicit-consent checks. | Repeat with exact candidate wheels, including any newly introduced release companion. Native Windows Docker/browser acceptance remains unverified. |
| #1130: preserve overrides, credentials, volumes and unrelated files; validate paths and ownership | Installed reviewed apply preserved custom Trino and Dagster settings, override sources, environment files, credentials and unrelated provider files. Existing Iceberg rows remained readable. Backups were 0700 directories and 0600 files. A real UID-12345 private bind failed API-UID-1000 access; private named-volume provisioning succeeded without changing host inputs. The retained stack exposed empty root-owned API binds; explicit reviewed repair retained their inodes and modes, then public queries and durable evidence passed. | Full exact-candidate transition and native Windows secret handling. Non-empty or custom bind ownership requires operator reconciliation. |
| #1130: delegate migrations and verify data backups | Existing MinIO migration delegation remains unchanged. Real PostgreSQL archives restored and matched all application tables: 35 in the earlier check and 47 with previous-release incident/usage schema. A corrupt archive was rejected without changing the retained rows. The installed API provider reported 004 required, applied it with backup confirmation, then reported compatible; retained typed object data remained unchanged. | Exact-candidate provider migration and validation, and verified object backup when a storage migration requires it. |
| #1130: concrete apply, private recovery, idempotency, no user-edit overwrite | Directly edited generated Trino configuration blocked apply. After explicit reconciliation, the installed reviewed plan applied twice without changing custom sources or credentials. Portable tests cover stale inputs and replacement rollback. Real Docker integration verified empty-bind repair rollback after receipt failure, repeat apply, and replaced-inode and symlink refusal. | Exact installed-candidate recovery, interrupted apply and platform acceptance. No automatic Git operation is added. |
| #1130: fresh and previous-release Windows and Linux journeys | Linux previous-release services ran with real retained object data and generated credentials. A customised Trino restart preserved both typed rows. Fresh local packaged startup and repeated ordinary start passed. | Complete exact previous-to-candidate transition and both platform journeys. No connected native Windows Docker/browser host is available. |
| #1135: fresh database and retained previous-release upgrade | Fresh and retained-upgrade local packaged PostgreSQL, Nessie, Dagster, Trino, API and UI journeys passed. The published previous stack started and seeded successfully in isolation; the earlier Dagster timeout did not recur. Installed reviewed legacy activation applied twice, preserving credentials, custom sources and target bindings. Provider-owned 004 and ordinary installed startup passed with retained typed object data. | Repeat against a distinct exact candidate BOM. |
| #1135: typed data, over 250 commits and scoped/unscoped Dagster history | Both local packaged journeys traversed 254 commits through API cursors and actual UI Next links after seeding 251 namespaces. A real legacy unscoped run and scoped origin/tag run produced exactly one selected Overview run in each journey. | Repeat with exact candidate artifacts. |
| #1135: six packaged UI routes and asynchronous history/compare/cursors | All six routes passed on fresh and retained-upgrade packaged stacks. Asynchronous branch detail/self-compare, two browser pagination clicks and 254 distinct visible commit hashes passed in each. Real Keycloak password/proxy login reached API-verified canonical viewer and populated Overview on both stacks. Environment/admin denial, proxy-session logout, forged-header and direct API no-token denial passed with trusted TLS in each journey. | Repeat with the exact candidate. No corporate-tenant or global IdP logout claim. |
| #1135: public bounded query, displayed rows, durable evidence and denials | Fresh and retained-upgrade packaged execution compared every expected header, row and cell, verified durable public query evidence, and rejected write and session overrides. Actual private API mounts, one live API process/replica and Trino runtime limits, TLS and authenticated reads passed. | Repeat on both exact candidate journeys. Generated configuration alone is never runtime enforcement proof. |
| #1135: no manual SQL, framework copies, patches or placeholder environments | Fresh installed CSV-template setup and ordinary start passed without manual schema SQL or framework-source injection. Installed retained activation, provider-owned 004 execution and ordinary startup also passed. Explicit saved development authentication enabled required/default authorisation; configured JWT startup correctly reported `verification_required`. The OIDC denial environment uses a real Nessie branch and Dagster location. | Repeat with exact released artifacts. |
| #1135: recovery, ports, redaction and readiness distinct from liveness | Fresh and retained-upgrade packaged backend outage, scoped recovery, unchanged API identity and restart-durable query evidence passed. DB-backed identity failed closed with 503; installed read-only storage checks independently detected both affected DB capabilities. Healthy DB plus configured preview now fails the outage contract. Provider/CLI logs are captured privately. | Repeat with the exact candidate. |
| #1135: exact BOM, retained failure evidence, no excluded routes | Previous distribution hashes and image digests were verified through the existing BOM installer. Workflow input plumbing now authenticates an explicitly selected previous stage and supplies its BOM. No route is excluded and no mock or local build is qualification. | Complete candidate/previous exact-artifact evidence. Unit, source, local packaged-code and backend checks cannot close these issues. |

The release owner must supply a distinct immutable candidate BOM, its hash-matched distributions, and pullable digest-pinned images that include these fixes and the coordinated product changes. Freeze the final release source and version first; the open release PR's current head does not contain these completion changes. Staging, signing, workflow dispatch, publication and release-PR merge each remain outside this local verification's authorisation. Those operations stay with the existing release process and #987 owner. A native Windows execution host is a separate infrastructure requirement, not an approval this driver can infer.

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
