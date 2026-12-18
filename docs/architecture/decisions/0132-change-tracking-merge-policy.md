# ADR 0132: Change tracking is an ingestion policy that table stores declare

## Status

Accepted (2026-12-18).

- Decision owner: Phlo project maintainers
- Applies to `phlo.ingest.dlt`, `phlo.ingest.sling` and any table store that declares merge policies; DuckLake is the first ([ADR 0089](0089-local-stack-ducklake-duckdb.md)).

## Context

Many sources can only be fetched in full. A plain merge replaces every incoming row, so each run rewrites the table, records every row as changed in the table's history, and keeps a record the source has removed live forever. On DuckLake each such run also adds a snapshot with a full set of new files. Users worked around it with their own hash columns and deletion passes outside Phlo (issue #1623). Separately, dlt splits lists of objects into child tables (`papers__authors`), and Phlo staged their parquet together with the parent's, mixing child rows into the parent table.

## Decision

1. **One policy argument, like `pii`.** `change_tracking` (`True`, or a mapping of `hash_exclude`, `soft_delete`, `current_view`) is accepted by the ingestion decorators and validated once by `phlo.ingest_policies.resolve_ingest_policies` into `phlo.capabilities.change_merge.ChangeMergePolicy`. Engines that cannot see rows (`ingestion_support` `none`) are refused by the same check as the other policies. It is not a `merge_config` key: merge_config describes deduplication, and this changes what a merge means.
2. **The store does the work, by capability.** `TableStoreSupport.merge_policies` names what a store can do (`change_detection`, `soft_delete`, `current_view`) and `ChangeMergeTableStore.change_merge_parquet` does it, returning inserted, updated, unchanged and deleted counts. `require_change_merge_support` is the one check, run before the source is read and before anything is written. Ingestion code never names a store.
3. **A content hash, not a column-by-column compare.** `_phlo_row_hash` is the MD5 of the JSON of every source column except the key, load metadata and `hash_exclude`. Load metadata changes every run and must not count as a change.
4. **Soft deletes are scoped by the batch.** A batch is the full set of live rows; with `scope` only keys whose whole scope tuple appears in the batch are judged, so child tables cut per parent work. Sling refuses an unscoped soft delete when a `where` clause narrows the batch. A key that comes back is live again. A run that returns no rows at all deletes nothing (dlt and Sling treat it as no data): an empty refetch is far more often an outage or an expired credential than a source that emptied, and soft-deleting the whole table on that signal would fail open. Sling allows it only for `full-refresh` replications; dlt cannot know whether a source refetches in full, so the user declares it by asking for it.
5. **Nothing changed, nothing committed.** DuckLake rolls back the transaction when no row changed, so the lake's history gains no snapshot, and updates changed rows in place so `table_changes` reports them as updates rather than a delete and an insert.
6. **Nested dlt child tables fail fast.** Staging refuses a load that produced child tables and names the fields, suggesting a JSON column hint or `max_table_nesting=0`.

## Consequences

- Full-refetch sources become cheap on stores that support it, and their history shows real changes only.
- Iceberg, Delta and ClickHouse do not declare merge policies yet, so `change_tracking` is refused on them with a message that says so; adding it is a store-side change.
- The table gains `_phlo_row_hash` and `_phlo_deleted_at` columns. Readers who want live rows use the current view or filter on `_phlo_deleted_at`.
- A dlt source that relied on child rows landing in the parent table now fails until it chooses JSON or flattening.

## Alternatives considered

- **Hash and delete in the ingestion engines.** Rejected: each engine would reimplement it, and only the store can avoid a commit when nothing changed.
- **Compare every column in SQL.** Rejected: wide tables make the predicate large and NULL-unsafe; one hash column is also useful to readers.
- **Load dlt child tables as their own Phlo tables.** Deferred: it needs one asset to own several tables. Failing fast stops the silent corruption now.
