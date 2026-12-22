### Added
- phlo-nessie: `phlo branch create NAME --from BRANCH@COMMIT` starts a branch from an earlier commit, so you can read a table as it was. The start of the commit hash is enough.

### Fixed
- phlo-nessie: `phlo tables history` lists every version of a table. It read the Iceberg metadata, in which Nessie keeps only the current snapshot, so it always showed one. It now reads Nessie's commit log and shows the commit and the row count of each version.
