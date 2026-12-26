# ADR 0198: Table files move to a bucket while the project runs

## Status

Accepted (2026-12-26)

- Decision owner: Phlo project maintainers
- Applies to `phlo storage use`, `MovableFilesStore`, `phlo.storage.files` and Observatory's Storage page.

## Context

A DuckLake project could keep its files in a bucket, but only when somebody wrote three settings and two secrets by hand before the first load. A wrong key showed as an error of DuckDB in the middle of a load. A project with tables had no way there at all, though most people want a bucket once they have something worth keeping.

## Decision

1. **A table store says whether its files can move** with `MovableFilesStore`. It names where they are, and plans a move: the settings and secrets of the new place, a trial of it, the copy, and a read of every table there. The command and the page know no store by name. DuckLake can do it because its catalogue names files by their path from the data folder. Iceberg and Delta write whole addresses into their files, so they do not offer it.
2. **The new place is tried first**, by writing, listing, reading and deleting a small file, and by DuckDB itself. An error says what to change.
3. **The files are copied twice.** The first copy runs beside the project. Then the services that run the project's code stop, and the second copy takes only what came since. Files are never changed after they are written, so one with the same name and size is the same file.
4. **The settings change last**, after every table was read from the new place. A failure before that leaves nothing to undo. A failure after it, such as a service that does not start, puts back the settings and the secrets together.
5. **The old files stay.** phlo says where they are, and a person deletes them.
6. **A bucket that holds something else is refused**, unless it has files of this same lake from an earlier try.
7. **The copy uses the S3 client that phlo already depends on.** It asks nothing of DuckDB, so files are copied as they are.

## Consequences

- Both places hold all files until somebody deletes the old ones.
- Everything passes through the computer that runs the command. Between two buckets that is slower than a copy inside the service.
- A backup from before the move restores the project with its files on disk, as it was then. A backup from after it needs the bucket, and says so.
- A setting that somebody has in the terminal or in the secrets file wins over `phlo.yaml`. The command stops when that would hide the new place.

## Alternatives considered

- **Write every table again in the new place.** It works for every table store, and loses the history of the tables.
- **Stop the project for the whole copy.** It is simpler, and a large lake would be down for hours.
- **Ask people to use `rclone` or `aws s3 sync`.** They would still have to know the folder layout, the settings and the order of the steps.
