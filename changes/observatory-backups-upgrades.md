### Added
- phlo-observatory: the Backups page makes, checks and restores a backup, sets a daily time, and sends copies to a bucket
- phlo-observatory: the Upgrades page looks for a newer Phlo, shows what it would change, upgrades, and goes back
- phlo: `phlo backup status`, `phlo backup remote on|off`, `phlo backup schedule enable --keep-days` and `phlo restore --keep-current`
- phlo: `phlo upgrade status --json` holds the plan, the past upgrades and which of them can be undone
- phlo-api: `/api/v1/host-looks/{kind}` returns what the host last saw (ADR 0148)

### Changed
- phlo: `phlo upgrade plan` succeeds and says so when there is nothing newer

### Fixed
- phlo: a restore, backup or upgrade no longer fails because of a service that was already broken before it
- phlo: a failed upgrade says which service did not start, with the last lines of its log, in place of the progress of every container
- phlo: going back to the release before counts as done when only a service stays down, and names that service
- phlo: an upgrade that was cut off, say by a power cut, can be undone right away, also from the page
- phlo: planning a failed upgrade again keeps the record and the saved files of the first try
- phlo: `phlo services start` names only the services that are not ready
- phlo-observatory: a table on a phone shows all its rows
