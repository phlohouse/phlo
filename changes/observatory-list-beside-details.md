### Changed

- Observatory: Home, Tables, a table's own page, Query, All runs and Services show far more at once. Each is a list with what you picked in it beside it, so you can go through problems, tables, rows, runs or services without leaving the page. On a phone you see one of the two at a time.
- Observatory: rows, headings and panels are closer together on every page. Text is no bigger or smaller than before.
- Observatory: small grey marks show how the last 24 loads of a table, or the last 24 hours of a service or a problem, went. Only what went wrong has a colour, and it stands taller too.
- Observatory: Home's list of what is coming up counts the loads and names their tables, instead of the schedule that starts them.

- phlo-api: `GET /api/v1/run-activity/upcoming` gives the next `turns`, each with its time and tables. They replace `next_at` and `next`.

### Added

- Observatory: a column of a table shows its smallest, average and largest value, how its values spread, and how it moved over the last days.
- Observatory: a row of a query's answer shows all of its values, the rows that share its most telling value, where its number sits among the others, and how its table is doing.
- phlo: the host helper keeps how each service did, and its memory and processor use, for each half hour of the last day.
- phlo-api: `GET /api/v1/tables` and `/api/v1/tables/about` give the last 24 loads of each table and how many rows each wrote, and `/api/v1/run-activity` the failures of each reason by hour.
- phlo-api: `GET /api/v1/run-activity/logs` gives the newest lines of a service that runs as a process, so Observatory on a puddle shows them.
- phlo-api: `GET /api/v1/run-activity/runs?subject=` gives the runs of exactly one table or job.

### Fixed

- phlo-transform: a test that fails says why in one sentence, such as `test returned 1 row(s)`, instead of printing the whole record of it.
- phlo: a service's line that gives its level as info, in any case or in a field of its own, no longer counts as a warning because of a word further on.
- phlo-superset: when its first start cannot install the Trino driver or prepare its database, it now stops there and says so. It used to carry on and fail later with `no such table: tables`.
