# ADR 0072: Versioned, forward-only migrations for Phlo's metadata database

## Status

Accepted (2026-12-03). Amends the apply order in [ADR 0070](0070-in-place-lakehouse-upgrade.md) §5 and §6: migrations now run before the upgraded stack starts.

- Decision owner: Phlo project maintainers

## Context

Phlo keeps its own state in the stack's Postgres database: run evidence, the
schema registry, incidents and query usage, lineage, operation controls,
Observatory settings, ingestion checkpoints, the sealed audit log and service
token nonces. Each store created its tables in its own way when it first
connected:

- Run evidence had a numbered, checksummed runner with its own version table.
- The API ran three SQL files with `IF NOT EXISTS` at startup, and kept one
  constraint rewrite (`004_configurable_environments`) as a separate command
  that the operator had to run by hand.
- Lineage ran every SQL file in its directory, but only when its tables were
  missing, so a later file would never reach an existing database.
- The other stores ran inline `CREATE TABLE IF NOT EXISTS` strings.

Nothing recorded which version of each store's schema a database held, so a
database written by a newer release could be served by an older one, and an
operator had no single answer to "is this database up to date?".

The roadmap named Alembic. Every one of these stores is raw SQL through
psycopg2, with no SQLAlchemy models to autogenerate from. Alembic would add a
second migration system and an environment per store without adding a
guarantee the stores need.

## Decision

1. **One ledger.** `phlo.metadata_schema_migrations` records, per component
   and version, the step's name, the SHA-256 of the SQL it ran, whether it was
   applied or adopted, and the Phlo release that recorded it. It lives in each
   database a store uses, created on first use.
2. **Components own numbered SQL steps.** A package declares a
   `SchemaComponent` (an ordered list of `Step`s numbered from 1) and registers
   it under the `phlo.metadata_schema` entry point. The first release with the
   ledger declares today's DDL as each component's steps unchanged, so a
   database from an earlier release adopts the ledger by re-running idempotent
   steps. Released steps are never edited: a test pins every released checksum.
3. **Online and offline steps.** Online steps are additive. A store applies
   them when it first connects, under one advisory lock and in one transaction,
   so a fresh lakehouse needs no migration command. Offline steps rewrite data
   or constraints that writers depend on. They carry a `ready` check and run
   only through `python -m phlo.metadata_schema --apply --backup-confirmed`. At
   startup, an offline step whose shape is already present is recorded as
   adopted. A new database (no ledger rows and none of the component's tables)
   runs it. Otherwise the store refuses to start.
4. **Fail closed.** A recorded version this release does not know (a database
   migrated by a newer release), a recorded checksum that differs from the
   shipped SQL, or a gap in recorded versions stops the store. Nothing is
   silently re-run or skipped.
5. **Forward only.** There are no down steps. Going back is
   `phlo upgrade rollback`, which restores the pre-upgrade backup (ADR 0069).
6. **Upgrades migrate before anything writes.** `phlo upgrade apply` now
   stops the old stack, installs packages and files, starts only the stores
   migrations need (`UpgradeMigration.requires`, Postgres by default), runs
   every registered migration in one-off containers, and only then starts the
   stack. The metadata schema runs from the API image
   (`phlo-api.metadata-schema`) and the Dagster image
   (`phlo-dagster.metadata-schema`), each covering the components installed
   there. Migrations run for every service the upgrade starts, including a
   stack that was stopped when the upgrade began.
7. **Operator commands.** `phlo migrate database status` reports every
   component's version against the installed release and one overall state:
   `current`, `pending` (only additive steps, which stores apply themselves on
   first connect, so a fresh lakehouse often shows it) or `migration-required`
   (a step needs writers stopped; stores refuse to start). Only the last is an
   error for operators and the Observatory development start. `phlo migrate database
   apply` backs up, stops the stack, applies pending steps with only Postgres
   running and restarts it, for a project whose packages were upgraded without
   `phlo upgrade`. `python -m phlo_api.migrations` stays as an alias of the
   module command.

## Consequences

- `004_configurable_environments` is step 5 of the `phlo-api` component. The
  API refuses to start on a pre-ledger database that still has the old
  constraint until `phlo upgrade apply` or `phlo migrate database apply` runs.
- A new schema change is a new SQL file plus a new `Step` and its checksum in
  `tests/metadata_schema/released_checksums.json`.
- The SQLite run-evidence store (local development only) keeps its own
  runner; the ledger is Postgres-only.
- PostgREST's role setup stays a superuser setup command and is not a
  component.

## Alternatives considered

- **Alembic.** Rejected: no SQLAlchemy models, one more system and a
  per-package environment for the same raw SQL.
- **Keep `IF NOT EXISTS` at startup.** Rejected: it cannot express a rewrite,
  cannot tell a newer database from an older one and never reached existing
  lineage databases.
- **Run offline steps at startup under a lock.** Rejected: running API and
  Dagster writers would see a half-migrated store, which ADR 0070 already
  rules out.
