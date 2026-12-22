### Changed
- phlo-dagster: `--select "+model"` and `"model+"` now take every asset upstream or downstream, as documented, instead of one layer; `++model` still means two layers
- phlo: `phlo services restart` returns once the restarted services are ready, and a full restart includes the optional services the project enabled
- phlo-dagster: `phlo materialize --wait` on a run held for approval says that it waits for approval and gives the approve command, instead of reporting a failure

### Fixed
- phlo-nessie: `phlo branch` commands reach the project's Nessie instead of always trying localhost:19120; `phlo branch diff` works with current Nessie, with branch names containing a slash, and lists every page; `phlo branch merge --dry-run` lists the tables that would change
- phlo-api: a table that exists only on the compared branch shows as added, not deleted
- phlo-iceberg: writes to one table at the same time (for example `phlo backfill --parallel`) retry on the new table version instead of failing with a commit conflict
- phlo-dbt, phlo-transform: a failed model shows the engine's own error in `phlo logs`, `phlo why` and the run, and dbt steps show the model's own build time and row count
- phlo-dlt: a failed contract names the columns and rules that broke, never the values
- phlo: a step that failed on a temporary error inside a library names that error, so repeated attempts are recognised as the same failure
- phlo-dagster: `phlo backfill` shows why each partition failed and the `phlo why` command for it, and `phlo why` suggests the partition to try again
- phlo: a wrong value in phlo.yaml is named in one line instead of a traceback
- phlo: `phlo connect --reader on` right after turning on query sign-in brings the stack up to date first instead of leaving Trino down
- phlo-dagster: `phlo status` checks MinIO, Nessie and Trino over HTTPS when TLS is on
- phlo-nessie: `phlo tables` works with TLS on, and `phlo tables history` shows dates and plain operation names
- phlo: `phlo dataset` commands find the installed state store
- phlo: services replaced by a phlo command, and setup jobs that finished, are no longer reported as having gone down
- phlo-dlt: `phlo workflow create` writes code that passes the project's own lint settings and tests, including for nullable fields
- phlo-api: the Observatory workflow wizard's generated token and API key headers read the secret from the environment
- docs: reload the project's code with `phlo services restart --service dagster-code`
