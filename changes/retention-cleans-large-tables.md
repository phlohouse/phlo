### Fixed

- Retention now cleans tables with many orphan files, and tables that are written to while it runs. Orphan cleanup no longer stops at a fixed number of files, and a new snapshot between the plan and the delete no longer invalidates the plan. The checks for branches, tags, dropped tables and writes in flight are unchanged.
- A retention step that the table store blocks now fails the run. It used to report success.
