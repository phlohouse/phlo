### Fixed

- File exports (`@phlo.export`) had no way to honour `access_policies`: a writer read tables with its own query, so masked columns and filtered rows left the stack in the files it delivered. `ExportContext.select(table, columns)` now returns SQL with every column mask and the row filter of the table's policy applied, whichever users the policy names, since the files' readers are nobody phlo knows. The export guide shows it; a writer's own query still reads raw data.
