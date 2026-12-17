### Fixed
- phlo: an observer that is slow or cannot be reached no longer holds back the run journal and the terminal view. Remote observe drains now deliver on their own thread (failed critical events are still spooled and replayed), so `phlo logs --run` and `phlo materialize` show a run's steps and its cause instead of "No steps were recorded for this run"
- phlo-dagster: a run's own events reach the run journal before its result is written, so a short run's steps no longer depend on the process's exit flush (they were lost when it did not finish)
- phlo: `phlo services add` applies the new service's settings to running services (adding the observer or the catalogue now reaches Dagster and phlo-api straight away instead of after the next `phlo services start`)
- phlo-airflow: a development stack puts only the installed packages' mounted sources on the Airflow path, so packages the project does not use no longer load their plugins and warn in every task's run tree
