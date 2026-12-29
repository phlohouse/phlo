### Fixed
- phlo-trino: starting Trino no longer makes `.phlo/trino/catalog` owned by
  Trino's container user (uid 1000) on the host. Trino joins the directory's
  group to write dynamic catalogues, and a directory an earlier release took over
  is given back to the user who generated it
