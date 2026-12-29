### Added

- Observatory: a new Home says what needs someone now, with each problem once, however many tables it stopped.
- Observatory: failed runs are grouped by what broke. Open a cause to see its tables, what it said and what to do, then run one table again, or all of them.
- Observatory: a run's log fills the page, opens at the error, can be searched, and follows the run while it is going.
- Observatory: a Logs page for every run and service together. It shows what is unusual and counts lines that say the same thing.
- Observatory: a Services page.
- phlo-api: `/api/v1/run-activity` and the routes under it, `/api/v1/runs/{run_id}/story` and `/api/v1/runs/{run_id}/lines`.

### Changed

- Observatory: the menu has five areas: Home, Data, Build, Runs and Lakehouse. Home replaces the Overview.
- Observatory: a run's page is `/runs/{run_id}`. `/pipelines/{job}/runs/{run_id}` is gone.
- `phlo logs`: a service that went down five times or more says "keeps stopping", with how many times.

### Fixed

- `phlo logs` and the API see what the services did when they run inside a container of the stack.
- Nessie is no longer reported as down in a project that keeps its tables in another catalogue.
