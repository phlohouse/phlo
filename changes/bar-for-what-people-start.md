### Added
- phlo-observatory: a bar at the bottom of every page follows what you start, such as a table update, a load of older days, a backup or an upgrade, and says how it ended. Each upgrade, move, backup, restart and tool change also has a page with its steps, times, services and log
- phlo-observatory: stop a backup or an upgrade that has not changed anything yet, and try a failed change again, from the bar or its page
- phlo-api: `/api/v1/work` lists what people started and how far it is, `/api/v1/host-jobs/{id}/stop` stops a request, and requests to the host say their steps, services and downloads
- phlo: commands that a page runs note named steps with their times, and the last time says how long the next one takes

### Changed
- phlo-observatory: windows for upgrades, services, tools, backups and table updates close once the work has begun

### Fixed
- phlo-api: a load of older days, and a job started on Airflow or DBOS, keep who started them
- phlo-api: a table that is tried again shows as running, and no longer as failed
