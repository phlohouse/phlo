### Fixed
- phlo-ducklake: keep every DuckDB extension in the project's folder. The first load
  downloaded one to `~/.duckdb` even when the project had it, so it failed without internet
