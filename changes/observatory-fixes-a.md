### Added
- phlo-api, phlo-observatory: save a new check of a table in the project from
  Observatory, without a pull request, unless the project has its changes
  reviewed (`POST /api/v1/assets/{asset_id}/audits/{proposal_id}/save`)

### Changed
- phlo-observatory: "Add a check" asks what should always be true in plain
  words, offers a range only for columns with numbers, and shows a pull request
  only where Git review is set up
- phlo-pandera, phlo-dlt: the check of a table's schema says "Every row fits the
  table's description"
- phlo-observatory: a table made from files says "Remove this table" instead of
  "Undo this load", as it takes away the table and all of its files
- phlo-observatory: where tables have no branches, an upload opens as a new
  table instead of on the page that tries a load on a branch

### Removed
- phlo-api, phlo-mcp: a backfill no longer takes `partition_set_name`; phlo asks
  the orchestrator for it

### Fixed
- phlo-api: load any older day again, not only the newest 501, and say which
  days there are when a range is refused
- phlo-api: try a range on a decimal column, and say so when a check does not
  fit what its column holds
- phlo-observatory: a table's page follows a load that was started from it, and
  "Update now" starts afresh the next time it opens
- phlo-transform: name each column of a check that no two rows are the same
- phlo-api: a table's page says how many rows its loads left when only its
  versions know it, as for tables built with SQL
- phlo-api: a new data product with a short name that is taken says so
- phlo-ducklake: a table whose rows are too few for files of its own no longer
  has a size of 0 bytes
- phlo-observatory: the page of a table made from files says that its last load
  failed and why, and that files changed since the last load
- phlo-observatory: the page of a dropped table says so and offers it back
- phlo-observatory: the Sources page and a table's own page say the same time
  for its last load
- phlo-observatory: a new data product says beside each field what is wrong
- phlo-observatory: an unknown table, data product or file table gives a
  not-found page with a link to the list instead of an error, and a page number
  past the end of the tables opens the last page
- phlo-observatory: a wrong part of an address, such as an unknown tab, no
  longer breaks the page
- phlo-observatory: a new schedule for a folder no longer shows the next look of
  the schedule before it
