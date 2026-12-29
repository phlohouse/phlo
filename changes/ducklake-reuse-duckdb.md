### Changed
- phlo-ducklake: load many tables about twice as fast. Each operation on the lakehouse
  loaded DuckDB's extensions again; they now stay loaded between operations, while
  the lakehouse itself is still closed after each one

### Fixed
- phlo-ducklake: tables saved at the same moment by one process no longer hold
  each other up for five seconds at a time in a SQLite catalogue; they take turns
