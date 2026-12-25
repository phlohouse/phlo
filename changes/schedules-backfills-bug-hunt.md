### Fixed
- phlo-dagster: run an asset at its `cron` when it reads tables with another schedule, with none or
  loaded by the day; it never ran
- phlo-dagster: cancel the run when `phlo materialize` or `phlo backfill` is stopped with Ctrl-C, and
  carry on with every day that is left with `phlo backfill --resume`; stopped at the wrong moment, it
  started one more day, or reported the run as failed and sent an alert
- phlo-dagster: keep launches apart by `--delay` when `phlo backfill --parallel` runs several at once,
  and let a day take longer than an hour
- phlo: refuse days written another way than `YYYY-MM-DD`, twice, or beside a date range in
  `phlo backfill`
- phlo-dagster: accept asset names with dots in `phlo backfill` and in every selection
- phlo-dbos: end a launch whose failure could not be recorded or shown; it hung
- phlo-dbos: do not count a day as built when a table that it needs had failed in the same backfill
- phlo-dbos: refuse a schedule that never comes, such as 30 February; it ended the worker
- phlo-dbos: refuse days that have not ended or lie before the asset's first day, as Dagster does
- phlo-dbos: do not call a launch interrupted that the worker has yet to start
- phlo-dbos: start a schedule that comes back to the project at its next time, not with a missed one
- phlo-dbos: end the worker when the command that started it is killed
- phlo-dbos: read the workflows from `PHLO_WORKFLOWS_PATH`, as Dagster does
- phlo-airflow: give the checks of a group's assets names of their own; two with the same name
  kept every DAG from loading
- phlo-airflow: build the day that a schedule was due for in runs that start after midnight
- phlo-airflow: end a load as soon as its run is cancelled, from Observatory or with Ctrl-C on
  `phlo materialize`, which left it running; it went on and wrote its rows. `phlo logs` now shows
  it as cancelled, and it sends no alert
- phlo-airflow: keep a task alive when a log line has a field called `target` or `msg`; an alert that
  could not be delivered ended the alert job and was sent twice later
- phlo-airflow: read the workflows from `PHLO_WORKFLOWS_PATH`
- phlo-dagster, phlo-dbos, phlo-airflow: retry at once with `retry_delay_seconds=0`, and on DBOS wait
  longer than an hour when the asset says so

### Removed
- phlo-dagster: the second, unreachable `phlo logs` and the unused `failure_alert_sensor`
