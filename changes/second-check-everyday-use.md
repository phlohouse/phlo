### Fixed
- phlo: a lake or pond installed from GitHub builds its service images from the installed
  commit, instead of starting the containers of the last release with newer settings
- phlo: `phlo services start` uses a port or other `env:` setting that changed in `phlo.yaml`,
  which reached the containers only after `phlo services init`
- phlo-api: the days of one backfill are listed in order, newest first, in Observatory's runs
- phlo-dlt: a load of a day without rows no longer prints long warnings about its columns
- phlo-observatory: the backup dialog of a project without containers says that the backup
  waits for a run that is going on, not that it cuts it off
- phlo-dbt: "Make it a table" works in a lake without a dbt project, which it starts, and the
  new table is linked to the tables that it reads
- phlo-observatory: "Update now" goes to the live tables, also when someone has left a branch
- phlo-observatory: the browser checks the names of new branches and metric models again
