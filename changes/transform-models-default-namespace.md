### Fixed
- phlo-transform: a model can read another model in a new project; models at the top of `transforms/` build into the `default` schema, a reserved word in DuckDB, and the engine wrote that reference unquoted, so the run failed
