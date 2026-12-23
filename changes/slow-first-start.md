### Fixed
- dagster, dbos, airflow: the first start may take up to ten minutes before Docker calls the service unhealthy, so
  `phlo services start` no longer fails on a slow container VM while the project is still being installed
