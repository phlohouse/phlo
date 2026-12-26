### Changed
- phlo: `phlo tables list`, `inspect` and `history` work with every table store,
  so also on a puddle, a pond, Delta and ClickHouse. They no longer come from
  phlo-nessie. `history` still names the commits of a catalogue with branches,
  and an error now gives its reason
- phlo: `phlo tables inspect --json` names the column of each partition instead
  of its number

### Added
- phlo: a table store offers `phlo tables` by implementing `TableInventory`

### Removed
- phlo-nessie: remove the `iceberg-cli` extra, which only the old `phlo tables`
  needed
