# ADR 0099: Scheduled, pruned and online backups, and point-in-time recovery for PostgreSQL

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers
- Builds on ADR 0069 (whole-lakehouse backup) and ADR 0078 (S3 destination); supersedes ADR 0078 decision 8 ("no pruning").

## Context

ADR 0069 backs up a whole lakehouse by pausing every writer. Nothing ran it on a schedule, nothing removed old sets, and the only way back was to the instant of a set. The v1 roadmap promised point-in-time recovery for the metadata stores. Phlo is a framework: each of these is a user choice, off by default, and must work through declared capabilities rather than code that names a service.

## Decision

1. **Capabilities are Compose labels.** The engine reads the project's rendered Compose files, never plugins (ADR 0069), so services declare backup capabilities as labels in their own `service.yaml`:
   - `phlo.backup.online: "true"`: the service's volumes and read-write project directories can be copied while it runs (atomic replace, deletes only unreferenced files). MinIO and the Dagster services declare it.
   - `phlo.backup.pitr: postgres-wal` with `phlo.backup.pitr.archive: <dir>`: a PostgreSQL server that archives every WAL segment into `<dir>`.
2. **Opt-in overlays.** A service definition may carry `backup.<feature>` overlays (Compose to merge, plus `command_args` appended after any TLS overlay). They apply only when `phlo.yaml` turns the feature on, so a default render is unchanged. The PostgreSQL package's `backup.pitr` overlay adds `archive_mode`, a gzip `archive_command`, `archive_timeout=300`, the `postgres-wal-archive` volume and the labels; its volume-setup service mounts the same volume so ownership is fixed.
3. **Online mode** (`backup.online`, `--online`): dump PostgreSQL first with everything running, then copy volumes and files. Only running services that write copied state without the online label, plus their running dependents, stop, and only for that copy. Live-copied volumes are digested from the archive. Offline stays the default.
4. **Point-in-time recovery** (`backup.pitr`): each backup set also takes a `pg_basebackup` of every archiving service. `phlo restore --to TIME --confirm BASE_ID` keeps a copy of the data volume, unpacks the newest base backup taken before `TIME`, replays the archive to `TIME`, promotes, and resets the recovery settings. Only PostgreSQL moves back; the object store is unchanged.
5. **Pruning** (`backup.retention`: `keep_last`, `keep_days`, `remote`): a set survives if any rule keeps it; the newest set, unreadable sets and sets an upgrade can roll back to always survive. Archived WAL older than the oldest kept base backup is removed. Remote sets are pruned only with `remote: true`; an object-locked set is reported and kept.
6. **Scheduling on the host** (`backup.schedule`, `phlo backup schedule enable`): a crontab line (Linux, macOS) or Task Scheduler task (Windows) runs `phlo backup run`, which creates, uploads, prunes and writes `.phlo/backups/last-run.json`. `phlo doctor` reports a failed or missed run.

## Consequences

- A default project renders and behaves exactly as before.
- Online backups keep queries and pipelines running; the API and Observatory pause for seconds. Table maintenance that deletes files during an online copy can leave a recent file out, so the docs say not to overlap them.
- A recovered catalogue can name files that snapshot expiry removed after the target time; recover within the snapshot retention window.
- The WAL archive lives on the same host as the data. It protects against mistakes, not disk loss; base backups travel with sets to `backup.remote`.
- A PostgreSQL major-version reload empties the archive: the new server starts a new WAL history.

## Alternatives considered

- **A scheduler container with the Docker socket.** Rejected: root-equivalent access in the stack, and the CLI would need the host's paths and engine context inside a container.
- **A Dagster schedule.** Rejected: Dagster is one of the services a backup stops.
- **Filesystem or volume snapshots for online copies.** Rejected: not available on Docker Desktop, Colima or Podman named volumes in general.
- **Online copies of every service.** Rejected: a service that writes SQLite or settings files in place would be torn; it must declare the capability.
- **Recovering the object store to the same time.** Rejected: data files are immutable and kept, so moving the catalogue back is enough within the snapshot retention window.
