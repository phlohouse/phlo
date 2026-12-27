### Fixed
- phlo: on a puddle, `phlo services add` gives running services the settings for a new tool before the
  tool's setup, so that Superset gets the project's metrics when the API runs already
- phlo-superset: starts again after a move from Trino to DuckDB
- phlo-api: on a puddle, a tool can use the token of a service account, as regulated mode needs
- phlo: `bearer` in an `Authorization` header is read in any letter case
