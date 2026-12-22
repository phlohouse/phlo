### Added
- phlo-dbos: run a project's assets on this machine without Dagster, a server or Docker.
  `phlo init <name> --orchestrator dbos` starts a DuckLake project whose `phlo materialize` runs
  assets side by side in its own process, checkpointed so that a killed run carries on with
  `phlo materialize --resume`. `phlo worker` runs cron schedules, watches, alerts and retention.
- phlo: `phlo doctor`, `phlo logs`, the project README and the next steps of `phlo init` no longer
  ask for services in a project whose orchestrator runs assets on this machine

### Fixed
- phlo: steps that run side by side in one process keep their own printed lines and debug detail in
  `phlo logs`, instead of each line appearing once per running step
- phlo: `phlo logs --run` shows the error of every failed step, not only the first, and
  `phlo why <asset>` explains that asset when several failed
- phlo: a check that runs as its own step (Airflow) is shown under its asset instead of as another
  attempt at it, and a run you cancelled is no longer listed as unusual
- phlo: `phlo why <asset>` answers for an asset that a provider built together with others in one
  step (dbt models on Airflow), instead of saying that it did not run
- phlo-dbt: `phlo dbt compile`, `run` and `test` on the host write the profile for the project's
  query engine; on DuckLake they tried to reach Trino
- phlo: the README of an Airflow project names Airflow's address instead of Dagster's
- phlo-alerting: a project without a local stack gets no "service health cannot be checked" alert
