### Fixed
- phlo-duckdb: `phlo duckdb query --format csv` quotes values that contain a comma, a quote or a
  line break
- phlo-duckdb: `phlo duckdb query --json` keeps columns that have the same name, as `id` and `id_1`
