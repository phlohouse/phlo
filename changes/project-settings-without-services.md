### Fixed

- Settings under `env:` in `phlo.yaml` now apply to every command. Before, they
  reached some commands only after `phlo services init`, which a puddle never
  needs: with `DUCKLAKE_METADATA_SCHEMA` or a bucket set there, a load wrote to
  one place and `phlo duckdb query` read from another.
- `phlo connect` describes a DuckLake whose catalogue address or bucket keys are
  project secrets. It used to say that the project had no DuckLake.
