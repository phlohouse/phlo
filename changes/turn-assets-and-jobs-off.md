### Added
- phlo: turn an asset off with `phlo assets off dlt_orders`, and on again with `phlo assets on dlt_orders`. `phlo assets list` shows what is off. Schedules, watches, backfills and selections such as `dlt_customers+` leave it out, running it by name is refused, and nobody is told that it is late. Its data stays readable, and what is built from it goes on with the last data. It works the same on DBOS, Dagster and Airflow, and is saved in the project's files, in `descriptions/`
- observatory: turn a table, a file that is sent out or a whole job off and on, on its page. Jobs and schedules lists what is turned off
- phlo-api: `POST /api/v1/turned-off` turns assets or a job off and on
