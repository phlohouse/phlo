### Fixed
- phlo-transform: write a contract with every column of a model that has
  `select *` and more in it. It had only the columns that were written out
- phlo-duckdb: say `timestamp with time zone` for such a column, not `timestamp`,
  so that a contract written from it holds
- phlo-duckdb: let models on a puddle or pond use `now() - interval 1 day`
