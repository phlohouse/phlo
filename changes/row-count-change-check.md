### Fixed
- phlo: `@phlo.observe(row_count_change=...)` now checks the table. It compares
  the number of rows with the load before, and warns or fails above the limits.
  Until now the limits were only listed and nothing looked at them
