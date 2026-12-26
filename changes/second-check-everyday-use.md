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
- phlo-observatory: "say where alerts go" in the settings opens the dialog that does it,
  also in a new project
- phlo-dagster: `phlo services start` waits for the Dagster daemon, and names it when it is not
  ready. It said that everything runs while the daemon failed again and again
- phlo: Observatory asks the computer again after phlo was updated from git, instead of saying
  that a page could not be loaded
- phlo: going back to a backup keeps the phlo that is installed, also one from git
- phlo: services that a backup stops for a moment are no longer reported as killed, in
  `phlo logs` and in alerts
- phlo: changing a setting no longer turns notebooks on in a project that does not run them
- phlo-pandera, phlo: `phlo schema list` and `phlo config validate` say what they looked at
- phlo-airflow, phlo-dagster, phlo-dbos: a table on another schedule that was built for a day
  without its input is built again when that day is caught up on
