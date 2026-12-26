### Added
- phlo: `phlo backup list --remote` says which project a backup is of when it is not of this one
- phlo: failed runs of `phlo migrate run` are listed by `phlo migrate status`

### Changed
- phlo: a restore unpacks the project's files beside the current ones and swaps them in when all are there, so it needs free space for both
- phlo: `phlo backup create --target` refuses a folder that is itself part of the backup
- phlo: `phlo backup schedule enable` refuses when scheduled runs could not open the secrets or the bucket without variables that only your shell has

### Fixed
- phlo: a backup made with `--online` while services wrote to PostgreSQL could not be restored, because its row counts were taken after the dump
- phlo: pruning a bucket that several projects share deleted the backups of the other projects
- phlo: pruning could delete the last whole backup when a newer one was damaged, also when the newer one is an incomplete one in a bucket, or a copied folder
- phlo: a restore could clear the project's state and then fail, on a link to an absolute path or a full disk. It now checks first, and puts everything back when it fails
- phlo: a backup of a project whose state holds a link that cannot be restored was reported as good. It is now refused, with the path
- phlo: `--remote` used a damaged local copy of a backup instead of downloading it again
- phlo: `phlo backup create --target` closed an existing shared folder to everyone else
- phlo: a linked state folder ended a backup with a Python traceback and without an alert
- phlo: deleting a backup from a bucket could leave its files behind when its manifest could not be read
- phlo: the warning about sending backups to the project's own object store knew only MinIO
- phlo: a load that ran during `phlo upgrade` made the upgrade fail and roll back
- phlo: `phlo migrate run` gave the first column of an Excel CSV file a wrong name, kept the old rows when it overwrote a table from a file without rows, and loaded rows that are longer than the header
- phlo: `phlo migrate schema` could pick the schema of another table whose name contains this one's
