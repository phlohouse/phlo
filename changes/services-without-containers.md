### Fixed
- phlo-dbos: `phlo materialize` and `phlo status` work when the worker runs as a process (`phlo services start --native`)
- phlo: `phlo storage`, `phlo retention` and Observatory's Storage page do too
- phlo: `phlo services start --native` starts phlo's helper, which Backups, Settings and Tools need
- phlo-observatory: Services shows the services that run as processes beside containers, and leaves out a setup step that is done
- phlo: a backup says so when a database runs as a process beside containers, instead of starting an empty container of it
