### Added
- phlo-dlt, phlo-sling, phlo-ducklake: `change_tracking` ingestion argument. A merge compares a content hash (`_phlo_row_hash`, every source column except the key, load metadata and `hash_exclude`) and writes only new or changed rows; a run with no changes commits nothing. `soft_delete` marks keys a full refetch no longer returns with `_phlo_deleted_at` (optionally scoped by parent columns), and `current_view` keeps a `<namespace>_current.<table>` view of live rows. Runs report `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`. Table stores declare it through `TableStoreSupport.merge_policies` and `ChangeMergeTableStore`; DuckLake supports all of it, and other stores refuse it before the source is read.

### Fixed
- phlo-dlt: a source whose records hold lists of objects no longer mixes dlt's child-table rows into the parent table. The run is refused with the field names and how to keep them (a JSON column hint or `max_table_nesting=0`).
- phlo-ducklake: reading a fresh project's lakehouse before its first write (for example a staged Sling load's schema probe) no longer fails on the missing catalogue file.
