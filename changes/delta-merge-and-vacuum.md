### Fixed
- phlo-delta: a merge fails when the data has a column that the table does not have. Before, the
  column was left out without a word
- phlo-delta: `vacuum` deletes the files that it reports. Before, it only listed them
- phlo-delta: the merge key can have a space or capitals in its name
- phlo-delta: table statistics and `load_table_schema` work with current versions of `deltalake`
- phlo: `deduplication_method="last"` accepts empty values in the order column, and prefers a row
  that has one

### Changed
- phlo-delta: a merge with an empty merge key is refused. Before, such rows were added again by
  every load
- phlo-delta: retention on a text column refuses text that does not start with a date such as
  `2026-12-01`. Before, it could delete recent rows
