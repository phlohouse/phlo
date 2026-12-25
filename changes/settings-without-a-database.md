### Fixed
- phlo: `phlo storage undrop` and other commands that read the Observatory settings work in a
  project without a PostgreSQL, which has the default settings. Before, they always failed there.
  When a database is configured and does not answer, they still fail
