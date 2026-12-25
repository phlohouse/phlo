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
