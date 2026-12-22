### Fixed

- Observatory: a CSV upload no longer stops with "The original base branch changed" when any other table is loaded after its destination is prepared. It stops only when its own table has appeared on the base branch, and says to choose another name. The page also waits long enough for the pipeline code to reload.
- Observatory: errors show what the API said, with secrets removed, instead of only a status number and a reference. A slow API is no longer called unreachable.
- Observatory and `/api/v1/schedules`: assets with a `cron` are listed as schedules, with their cron and time zone, and their automatic runs can be paused and resumed.
- A contract that fails before its asset stops with an error is recorded as a failed check, on Dagster, Airflow and DBOS. The Overview counted it as not evaluated.
- The local development admin can open Governed Datasets and see what installing a package would change. Existing projects get this with `phlo services init`.
- Observatory: opening a dbt model on the Transform page shows its file, read only, instead of failing with a 503.
- Observatory and `/api/v1/services`: every service of the stack is listed with how it is, so one that keeps restarting is visible with its restarts and exit code.
- Observatory: a notebook says why it cannot run when notebook kernels are not installed, and how to add them.
- `phlo why` no longer blames a service for an error that is not about it.
