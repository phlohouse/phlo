# ADR 0074: PostgreSQL major-version and Nessie image upgrades in phlo upgrade

## Status

Accepted (2026-12-03). Adds a step to the apply order in [ADR 0070](0070-in-place-lakehouse-upgrade.md) §5, after generated files and before data migrations ([ADR 0072](0072-versioned-metadata-schema-migrations.md)).

- Decision owner: Phlo project maintainers

## Context

`phlo services upgrade` kept the PostgreSQL and Nessie services' volumes and
commands across a template upgrade, but refused any change to their images
with "provider-owned backup, supported migration and data validation required".
That covered three different cases:

- A PostgreSQL minor release (18.4 to 18.5) reads the same data directory. It
  only needs the image switched.
- A PostgreSQL major release (18 to 19) cannot read the old data directory at
  all. It needs the data dumped from the old server and restored into a new
  one.
- Nessie stores its repository in PostgreSQL through JDBC. Nessie's server
  upgrade notes say a stopped upgrade works from any 0.61.0 or newer release.
  Earlier releases changed the persisted key-index format.

So every release that bumped one of these images blocked `phlo upgrade` and
left the operator to work out which case applied.

`phlo upgrade apply` already takes a whole-lakehouse backup before it changes
anything ([ADR 0069](0069-whole-lakehouse-backup-and-in-place-restore.md)).
That backup holds a `pg_dump` of every database from the old server, which is
exactly what a major-version move needs. Restores load into whatever server is
running, so they work across major versions.

## Decision

1. **Classify image changes.** The generated-file review treats a PostgreSQL
   image with the same major version tag as a plain change. It treats Nessie
   0.61.0 or newer moving to the same or a newer release as a plain change too.
   A PostgreSQL major upgrade is left to `phlo upgrade`. Everything else stays
   a blocker: a downgrade, a tag without a version, Nessie from before 0.61.0,
   and any MinIO change.
2. **Only `phlo upgrade` moves PostgreSQL across major versions.** On its own,
   `phlo services upgrade` refuses a major change, because only `phlo upgrade`
   takes the backup it restores from. `phlo upgrade` passes an internal flag
   (`--major-by-upgrade`) to both review and apply. The plan records
   `major_changes: {postgres: {from, to}}` and prints what apply will do.
3. **Reload from the upgrade's own backup.** After the generated files carry
   the new image and with the stack stopped, apply does the following:
   - copies the old data volume to a new, unlabelled volume
     `<volume>-before-<backup id>`;
   - removes the PostgreSQL container and its data volume;
   - starts the new server so it initialises an empty data directory;
   - restores roles and every database from the backup;
   - reconciles row counts against the backup manifest.

   A mismatch or failure stops the upgrade and triggers its rollback. Data
   migrations and the stack start run after this step.
4. **Rollback.** The journal records that the data directory is being replaced
   before it starts. Rollback then removes the new data volume, so the
   previous server initialises an empty one, and restores the same backup
   into it.
5. **Keep the old data.** Nothing removes the `-before-` volume. Compose does
   not own it, so `docker compose down -v` leaves it too. The operator deletes
   it when satisfied.

## Consequences

- Image bumps of PostgreSQL minor releases and of Nessie no longer block
  upgrades.
- A PostgreSQL major upgrade takes as long as a restore of the backup, and it
  needs disk for one extra copy of the data directory.
- Restoring a dump runs PostgreSQL's own `initdb` defaults for the new
  server, so settings carried only in the old data directory (not in the
  dump, Compose or the image) do not survive. Phlo keeps none there.
- Nessie version-store type changes (JDBC to JDBC2) are not image changes.
  They stay out of scope.

## Alternatives considered

- **`pg_upgrade` in a container holding both majors.** Rejected: it needs both
  servers' binaries in one image, which upstream does not publish. It also
  links or copies the data directory in ways that differ across platforms.
  The backup already holds a verified logical copy.
- **A new volume name per major version.** Rejected: it changes the
  generated Compose file's volume keys, which the upgrade otherwise keeps
  stable, and it leaves the old volume reachable under the same service.
- **Keep blocking image changes.** Rejected: every release with an image bump
  became a manual upgrade.
