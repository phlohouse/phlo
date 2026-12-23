### Fixed
- dagster, dbos, airflow, nessie, trino: the first start may take up to ten minutes before Docker calls the service unhealthy, so
  services that wait for them start on a slow container VM too
- services: when a service is not ready in time, `phlo services start` says how to allow it longer
- dbt: reading a dbt project may take up to ten minutes instead of one, so a large project or a slow machine no longer ends in
  "dbt asset discovery failed: manifest_unavailable"
