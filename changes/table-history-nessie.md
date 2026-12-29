### Added
- phlo-nessie: `phlo branch create NAME --from BRANCH@COMMIT` starts a branch from an earlier commit, so you can read a table as it was. The start of the commit hash is enough.
- phlo: catalogues that keep their own table history can offer it with the `CatalogTableVersions` capability, and table stores with `TableHistoryStore`.

### Fixed
- phlo-nessie, phlo-iceberg, phlo-api: `phlo tables history` and a table's snapshots in Observatory list every version. They read the Iceberg metadata, in which Nessie keeps only the current snapshot, so they always showed one. The versions now come from Nessie's commit log, and `phlo tables history` shows the commit and the row count of each.
- phlo-nessie, phlo-iceberg: rolling a table back to an earlier snapshot works with Nessie. The earlier version is committed again, and the history stays.
