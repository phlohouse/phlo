### Changed
- phlo-observatory: jobs that only a schedule made are called after their time,
  such as "Every day at 06:00", and commands start with `uv run`
- phlo-transform: checks say what they look for, such as "id is never empty"
- phlo: Passwords and keys leaves out secrets for a service that the project
  does not run; a service declares them with `only_with`

### Removed
- phlo-observatory: the "Harder states" page, which showed made-up examples

### Fixed
- phlo-api, phlo-observatory: Sources says when a table that loads one day at a
  time was last loaded, and how many rows each load wrote; it said "Never"
- phlo-observatory: History says how many rows a load added to a DuckLake table
  and which run did it; it said "Added no rows"
- phlo-observatory: charts and pivots take exact numbers, such as prices
- phlo-observatory: Map opens in a project that has no tables yet
- phlo, phlo-api, phlo-duckdb, phlo-clickhouse: SQL with a mistake says which
  line and word it is near; an open quote was an unexpected error
- phlo-api, phlo-observatory: Logs names the tables that a failure stopped
- phlo, phlo-observatory: Upgrades and Notebooks say what to do in a project
  without containers, where they named commands that do not work there
- phlo-api, phlo-dlt: Sources offers a file on a branch of its own only where
  tables have branches
- phlo-observatory, phlo-dagster: Settings leaves out upkeep of tables, such as
  joining small files every night, where the orchestrator does not do it
- phlo-observatory: New incident says what is missing before it can be created
- phlo, phlo-api: a data product says in plain words why it cannot be published
