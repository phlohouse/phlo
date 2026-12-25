### Fixed
- phlo: moving SQL from DuckDB to Trino finds what Trino refuses or reads differently, such as `median`, `any_value`,
  `log(100)`, `INTERVAL 1 DAY`, `ILIKE`, `QUALIFY` with `SELECT *`, `regexp_replace` without `'g'` and names reused in
  the same `SELECT`. It rewrites what it can and reports the rest; it used to pass about 50 of these without a word
