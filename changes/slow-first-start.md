### Fixed
- dagster, dbos, airflow, nessie, trino: the first start may take up to ten minutes before Docker calls the service unhealthy, so
  `phlo services start` no longer fails on a slow container VM while a service is still starting
- dbt: reading a dbt project may take up to ten minutes instead of one, so a large project or a slow machine no longer ends in
  "dbt asset discovery failed: manifest_unavailable"
