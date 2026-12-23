### Added

- `@phlo.export(cron="0 6 * * *")` writes and delivers a set of files on a schedule. An export with the same schedule as the table it reads runs in the same run, after it
- `phlo init --template online-shop` starts the project of the [Learn course](https://phlohouse.com/docs/learn), with a week of a small shop's data in it

### Changed

- `phlo init` run from a phlo that was installed from a git repository writes that repository into the project's `pyproject.toml`, so the project gets the same phlo without another command

### Fixed

- `phlo connect duckdb` links to DuckDB's own documentation about its clients instead of a page about Iceberg
