### Fixed
- phlo-iceberg: retention `snapshots` windows and table maintenance now free object storage on Nessie tables, where snapshot expiry never found anything to remove and Trino refused with "GC is disabled"; files no branch, tag or in-window commit still reaches are deleted

### Added
- phlo: `CatalogLiveMetadata` capability, through which a catalog that keeps references lists the table metadata that is still live; Nessie implements it
- phlo-iceberg: orphan-file cleanup executes an exact, token-bound deletion set, through `phlo operations maintenance plan --operation orphan_cleanup`, the continuity API and scheduled maintenance, and refuses when the catalog cannot prove which states are live
