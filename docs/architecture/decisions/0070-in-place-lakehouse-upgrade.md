# ADR 0070: In-place lakehouse upgrade with backup and rollback

## Status

Accepted (2026-12-02). Amended by [ADR 0072](0072-versioned-metadata-schema-migrations.md), which moves provider migrations before the upgraded stack starts. Supersedes the supported-version-pair upgrade in [ADR 0049](0049-v1-continuity-and-upgrade-contract.md) §5, which only ever ran against a fixture. Builds on [ADR 0069](0069-whole-lakehouse-backup-and-in-place-restore.md) for backups.

- Decision owner: Phlo project maintainers

## Context

Upgrading a Phlo lakehouse touched five things that each had their own command
or none: the project's locked packages (`uv lock`), generated service files
(`phlo services upgrade`), service images (`phlo services start`), provider data
migrations (`python -m phlo_api.migrations`, Dagster's `instance migrate`) and the
data itself, which had no live backup. The only command named "upgrade" with a
rollback, `phlo operations upgrade`, accepted one fixture version pair and staged
version markers in a scratch directory. An operator could not upgrade a real
lakehouse and get back to where they started if it went wrong.

Three facts shape the design:

- Apply replaces the project's `.venv`. A command running from that environment
  replaces its own code halfway through.
- The *old* release owns its stack: only it knows how to stop and start what it
  generated. The *target* release owns its generated files and migrations.
- A Phlo release changes package versions, generated files and image tags
  together, so they must move, and move back, as one unit.

## Decision

1. **One command family.** `phlo upgrade plan`, `phlo upgrade apply`,
   `phlo upgrade rollback` and `phlo upgrade status` upgrade a `phlo init`
   project in place. Nothing else is needed for a supported upgrade.
2. **The target release drives, from an isolated environment.** When
   `phlo upgrade` runs from any other environment, including the project's
   own, it re-runs itself with `uv tool run --from 'phlo[defaults]==<target>'`
   plus every other Phlo package the project locks, pinned to its target
   version. The engine refuses to act otherwise, so a half-replaced driver never
   runs a step.
3. **Plan is mutation-free and binding.** Plan resolves the target lock in a
   scratch copy (`uv lock --upgrade-package` for every Phlo package), reviews
   generated files with the target's `phlo services upgrade --dry-run` and
   records running services, image changes and registered migrations. Edited
   generated files and provider migrations that `services upgrade` reports are
   blockers. The plan token covers all of it; apply refuses if `pyproject.toml`,
   `uv.lock`, `phlo.yaml`, the candidate lock or the generated-file plan changed.
4. **Backup before change.** Apply counts every Iceberg table's rows through
   Trino, snapshots the project files it may change and takes a whole-lakehouse
   backup (ADR 0069) before it stops anything. A failure up to here changes
   nothing.
5. **Apply order.** Stop the old stack with the old `phlo services stop`;
   install the target lock with `uv sync --frozen`; re-render the generated files
   with the newly installed `phlo services upgrade` in the project environment
   (generated Compose embeds paths from that environment) and apply them only if
   they change no path the plan did not review; start with the target
   `phlo services start`;
   run provider migrations; wait for every previously running service to be
   healthy and require identical row counts.
6. **Provider-owned migrations.** Providers register `UpgradeMigration` objects
   under the `phlo.upgrade_migrations` entry point. Each names a Compose service
   and check/apply commands. Apply runs them in one-off containers of that
   service while the service and the writers it names are stopped. Check exit 0
   means compatible, 1 means required; anything else fails the upgrade. The
   first two are the API's environment constraints (004) and Dagster's
   `instance migrate`.
7. **Rollback is the inverse, from the same backup.** On any failure after the
   backup, apply stops the stack, restores the snapshot (package lock, generated
   files, the generated-file receipt), reinstalls the old packages, restores the
   backup in place and starts the old stack with the old CLI, then re-checks
   health and row counts. `phlo upgrade rollback <token> --confirm <token>`
   does the same later for an applied upgrade and discards data written since.
   `--no-rollback` leaves a failed upgrade in place for diagnosis.
8. **Durable journal.** Every step is journalled under
   `.phlo/upgrades/<token>/`. One upgrade or rollback runs at a time per project.
   Plans, journals, snapshots and backups are kept after success.

## Consequences

- Upgrading is `phlo upgrade plan` then `phlo upgrade apply`. A project from a
  release without the command upgrades with
  `uvx --from 'phlo[defaults]' phlo upgrade plan` once.
- Downgrades are not upgrades. Going back is only through rollback, which uses
  the backup rather than reverse migrations, so migrations need no down step.
- Rollback discards writes made after the upgrade began. The confirmation says
  so.
- The fixture `phlo operations upgrade` and its version-pair policy are removed
  with the rest of the fixture continuity code (ADR 0069).
- Projects must be locked with `uv`. A project without `uv.lock` is refused with
  the command that fixes it.

## Alternatives considered

- **Upgrade from the project's environment.** Rejected: `uv sync` replaces the
  running code, and a pre-feature release cannot drive its own upgrade.
- **Reverse migrations for rollback.** Rejected: every provider would need a
  correct down path. Restoring the pre-upgrade backup is one tested path.
- **Run migrations against live writers.** Rejected: the API migration requires
  stopped writers, and Dagster recommends the same.
