### Fixed
- trino: access rules from `access_policies` and `query_auth` take effect
  without a restart. Both Trino servers re-read them every 10 seconds
  (`security.refresh-period`), and the read-only preview server rebuilds its
  merged rules when `phlo services init` rewrites them, so editing
  `access_policies` and running `phlo services init` revokes access within
  seconds without interrupting running queries or pipelines
