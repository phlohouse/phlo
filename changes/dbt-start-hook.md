### Fixed
- phlo-dbt: the dbt compile that runs after `phlo services start` failed in every project, because the hook wrote the dbt profile on the host (with the host's published Trino port) for a compile that runs inside the Dagster container. The changed profile also made the first dbt run after each start parse the whole project again. The hook now leaves the container's profile alone.

### Changed
- phlo-dbt: the start hook no longer waits 5 seconds first, runs `dbt deps` only when the project declares packages, and no longer restarts the Dagster webserver and daemon (Dagster's code server holds the definitions, so the restart only delayed start).
