### Fixed

- `/api/v1/services`: an environment that names no Compose project no longer shows the health of the stack the API runs in.
- Observatory: error messages leave out SQL in any case, the query part of links (which can hold a signature) and internal errors.
- Observatory and `/api/v1/schedules`: pausing automatic runs from a job page names the assets of other jobs that stop too.
