### Added
- phlo: an `orchestrator_read_model` capability lets the Observatory read and drive any orchestrator; phlo-airflow implements it over Airflow's REST API, so assets, jobs, runs, schedules, partitions, check history, run logs, launch, backfill, retry, cancel and schedule on/off work on Airflow projects
- phlo-api: an `airflow` extra, selected automatically when the stack runs Airflow

### Changed
- phlo-airflow: Apache Airflow moved to the `phlo-airflow[runtime]` extra; `phlo[airflow]` still installs it
- phlo: orchestrator adapters declare the services that keep each run's `phlo/ref` tag (`run_ref_tag_services`), which turns Observatory actions on for Airflow stacks

### Fixed
- phlo-api: a stale materialization estimate, a run or schedule in the wrong state, or an orchestrator refusal no longer blocks later actions on the same asset, run or schedule
- phlo-api, Observatory: orchestrator-neutral wording where text said Dagster on any orchestrator
