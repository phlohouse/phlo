### Added
- phlo: a new stack, `pond`, for a small team sharing one machine: DuckLake with its catalogue in the
  stack's PostgreSQL and its files in SeaweedFS, queried by DuckDB and run by DBOS
  (`phlo init <name> --stack pond`)
- phlo-ducklake: `DUCKLAKE_CATALOG: postgres` keeps the catalogue in the project's own PostgreSQL,
  with nothing else to set
- phlo-transform: the engine is downloaded for Linux, macOS and Windows on first use, so a project
  without Docker needs no Rust and no 15 to 20 minute build

### Changed
- phlo: the stacks are called `puddle` (was `ducklake`), `pond` and `lake` (was `lakehouse`, still the
  default), and `phlo init` says what each is for. A stack starts on its own orchestrator and SQL
  engine: DBOS and phlo-transform on a puddle and a pond, Dagster and dbt on a lake
- phlo: the extras are `phlo[puddle]`, `phlo[pond]` and `phlo[lake]`, with an orchestrator's extra
  beside them (`phlo[lake,dagster]`). `phlo[defaults]` still installs a lake on Dagster

### Removed
- phlo: the extras `ducklake`, `ducklake-core` and `lakehouse-core`

### Fixed
- phlo: moving back to a stack takes along days that were loaded again since, at their new time
- phlo-ducklake, phlo-duckdb: an error about a PostgreSQL catalogue that does not answer no longer
  shows its password, and `phlo duckdb` reports it without a traceback
- phlo-api: previews of tables that phlo-transform builds work instead of answering 503
- phlo: `phlo connect` gives tools outside the stack an address of the object store they can reach
