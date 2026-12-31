### Added
- phlo: a timetable for phlo's own jobs, apart from your runs. `phlo upkeep`
  lists them, changes their times and runs one now
- phlo: phlo looks for a newer version of itself once a day while its helper
  runs, and says so. It installs nothing. `upkeep: {updates: never}` turns it off, and
  `phlo upgrade check` checks right away
- phlo-observatory: an Upkeep page under Lakehouse shows when each of phlo's
  own jobs runs and how the last run went. You can run a job now or turn it
  off there. Home and the menu say when there is a newer phlo or a job did not
  work
- phlo-api: `GET /api/v1/upkeep` returns the same information

### Changed
- phlo: phlo now makes scheduled backups itself while it is running, instead of
  through a crontab line for each project. They follow the project's
  `timezone`. If one is missed, phlo makes it soon after it is running again.
  Run `phlo backup schedule enable` once in each project where they were on
