### Fixed
- phlo-dlt, phlo-files: with write-audit-publish, rows of a run that was not published are
  read again by the next run. They were skipped before
- phlo-files: when a new parser version returns fewer parts of a file, the parts that the old
  version returned no longer count as the current ones. The `version` of a parsed file now
  names its parser too
- phlo-dlt: keep infinite numbers, which were stored as empty values
- phlo-sling: deliveries to a `connection://` database keep the texts `\N` and `NULL`, which
  arrived as empty values
- phlo: Parquet files with intervals can be delivered to databases, as ISO 8601 text
