### Added
- phlo: opt-in scheduled backups: `phlo backup schedule enable|disable|status` installs `phlo backup run` in cron or Task Scheduler, records `backup.schedule`, and `phlo doctor` reports a failed or missed run
- phlo: opt-in backup pruning with `backup.retention` (`keep_last`, `keep_days`, `remote`) and `phlo backup prune [--apply]`; the newest set and sets an upgrade can roll back to are always kept, and archived WAL no kept base backup needs is removed
- phlo: opt-in online backups (`backup.online`, `phlo backup create --online`): services declaring `phlo.backup.online` keep running, so only the API and Observatory pause briefly
- phlo: opt-in point-in-time recovery for PostgreSQL (`phlo backup pitr enable`, `phlo restore --to TIME`): WAL archiving through the PostgreSQL service's `backup.pitr` overlay and a base backup in every set
