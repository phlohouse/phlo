### Added
- phlo-observatory: show a load of many days as one line in Runs, with how many days are done, the day it is on, about how long is left and which days failed
- phlo-observatory: stop a load of many days at once, try again only the days that failed, and copy the command that loads the rest of a stopped one
- phlo-observatory: show what is running now on Home, and how many runs are going beside Runs in the menu
- phlo-api: add `GET /api/v1/run-activity/backfills/{backfill_id}` and `POST /api/v1/run-activity/backfills/{backfill_id}/cancel`
- phlo: tag each run of a backfill with the load that it belongs to, on DBOS, Dagster and Airflow

### Changed
- phlo-api: count the runs of a backfill as one in `/api/v1/run-activity` and list them as one in `/api/v1/run-activity/runs`

- phlo: `phlo backfill --resume` goes on with the same load in Observatory
- phlo-airflow: name a run `<dag>~<run>` in the journal, alerts, `_phlo_run_id` and `phlo materialize`, as Observatory does

### Fixed
- phlo-airflow: show the log and the cause of a run in Observatory, which looked for them under another name and found none
- phlo-airflow: count a run that was cancelled while it loaded as cancelled, not as failed, and send no alert for it
- phlo-dbos: `phlo backfill --resume` skips the days that were loaded before the backfill was stopped, where it built all of them again
