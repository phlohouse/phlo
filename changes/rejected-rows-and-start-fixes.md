### Fixed
- phlo: `rejected_rows` on a protected table needs an `access_policies` entry that masks
  `rejected_row` for the same users, not just any entry for the rejected table
- phlo: `phlo query --tables` follows `--limit`, and lists every table without it
- phlo: `phlo services start` recognises an Observatory image of another version instead of
  waiting for it until it fails
