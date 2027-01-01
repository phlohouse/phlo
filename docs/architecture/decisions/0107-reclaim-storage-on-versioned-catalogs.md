# ADR 0107: Reclaim storage on catalogs that keep references

## Status

Accepted (2026-12-08).

- Decision owner: phlo project maintainers
- Builds on ADR 0049 (plan-first maintenance), ADR 0082 (declared capabilities, not engine names) and ADR 0083 (opt-in data retention).

## Context

On the default catalog, Nessie, snapshot expiry never freed any storage:

- Nessie keeps one snapshot in each table metadata file. A table's history is the chain of Nessie commits, each pointing at an older metadata file, so the snapshot-expiry plan never had a candidate.
- Nessie marks its tables `gc.enabled=false`, so Trino's `expire_snapshots` refuses anyway ("Cannot expire snapshots: GC is disabled"). Branches, tags and commit history share files under the same table location, so deleting what one metadata file no longer reaches could break another branch.
- Orphan cleanup only compared files with the current metadata of one reference, which is unsafe with branches, so it was planning-only.

The result: retention's `snapshots` window deleted rows from the current table, but the files holding them stayed in object storage, and every write grew storage for good.

## Decision

1. **The catalog says what is still live.** A catalog capability that keeps references declares `supports_refs` and answers `CatalogLiveMetadata.live_metadata_locations(table_location, since)`: every metadata file under the table that a branch or tag head, a commit inside the window, or the state in force at the start of the window points at. Nessie implements it from its v2 API (references, commit log, entries) and raises on any incomplete listing.
2. **The table store decides garbage from that evidence.** Iceberg orphan cleanup unions the files every live metadata file reaches (metadata log, statistics, manifest lists, manifests, data and delete files), lists the whole table location, and plans the files older than the window that nothing live reaches. No catalog or engine is named in that code.
3. **Fail closed.** If a registered catalog declares `supports_refs` but cannot answer, or the table says `gc.enabled=false` and no catalog can list its live states, or the answer fails, the plan records `catalog_ref_evidence: unavailable` and apply is refused.
4. **Exact deletion set.** Orphan cleanup now executes: the confirmation token binds the candidate list, the store re-plans from fresh evidence and checks the token, then deletes exactly those files, each checked to sit under the table location. Files and commits that other writers add in between are not part of the token: they cannot be candidates, and a table that is written all the time would otherwise never be cleaned. Deleting unreferenced files is idempotent, so a partial failure is retry-safe. Orphan cleanup needs no engine executor.
5. **Files that no version used stay longer.** A file that no known version of the table had is either left by a failed load or written by one that has not committed yet, and storage cannot tell which. It is deleted only when it is older than seven days, whatever the window. A shorter window is for versions, whose files it still deletes on time.
6. **Going back and cleaning up exclude each other.** Rolling a table back, or bringing back a dropped one, makes old files current again, and a cleanup that looked just before would still delete them. Both hold a lock file of the project (`.phlo/state/table-files`), and going back first checks that every file of that version exists.
7. **Retention uses both steps.** `expire_history` expires snapshots older than the window (through the maintenance executor, as before), then removes unreferenced files older than the window with its own confirmed plan, and reports `files_removed`. The window decides how much is removed, so retention sets no limit of its own on files or bytes; a plan that another writer made stale is made again. Scheduled maintenance and `phlo operations maintenance` (`orphan_cleanup`) use the same plan and apply.

The order of these steps is checked as a TLA+ model, [`StorageCleanup.tla`](../formal/StorageCleanup.tla). `make check-specs` runs it.

## Consequences

- A load may take up to seven days, or the window if that is longer. After that, its files can go before it commits.
- A tool other than phlo that goes back to a version older than the window does not take the lock. While a cleanup runs, it can end up with a version whose files are gone.
- On Nessie, history older than the window stops being readable through old commits once its files are removed; branch and tag heads and states inside the window are kept.
- A long-lived stale branch keeps its files. Deleting the branch frees them on a later run.
- Catalogs without references (one metadata chain per table) need no catalog evidence: the table's own metadata decides.
- A third-party catalog that keeps references must implement `CatalogLiveMetadata` before storage cleanup will run against its tables.

## Alternatives considered

- **Run Nessie GC (the Java mark-and-sweep tool).** Rejected for now: it is a separate JVM service, sweeps the whole repository on its own cutoff rather than one table's confirmed plan, and does not report through phlo's plan, token and journal.
- **Set `gc.enabled=true` and let Trino expire.** Rejected: Trino's expiry only sees one reference, so it would delete files other branches still read.
