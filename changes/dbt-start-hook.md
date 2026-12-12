### Changed
- phlo-dbt: the dbt hook after `phlo services start` no longer waits 5 seconds first, runs `dbt deps` only when the project declares packages, and no longer restarts the Dagster webserver and daemon (Dagster's code server holds the definitions, so the restart only delayed start). Start in a medium lakehouse went from 97 to 88 seconds.
