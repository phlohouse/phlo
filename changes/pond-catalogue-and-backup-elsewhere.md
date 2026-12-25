### Fixed
- phlo-ducklake, phlo-duckdb: a pond, or any lake with its catalogue in PostgreSQL, can be
  read and written again. It failed with `Unknown secret storage found: "local_file"`
- phlo-observatory: on a computer that does not run the project's backup schedule, such as
  your own when the server does, the Backups page says so calmly instead of as an error
