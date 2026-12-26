### Fixed
- phlo: a lake or pond installed from GitHub builds its service images from the installed
  commit, instead of starting the containers of the last release with newer settings
- phlo: `phlo services start` uses a port or other `env:` setting that changed in `phlo.yaml`,
  which reached the containers only after `phlo services init`
- phlo-api: the days of one backfill are listed in order, newest first, in Observatory's runs
- phlo-dlt: a load of a day without rows no longer prints long warnings about its columns
- phlo-observatory: the backup dialog of a project without containers says that the backup
  waits for a run that is going on, not that it cuts it off
