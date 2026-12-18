### Added
- phlo-ducklake: `DUCKLAKE_METADATA_SCHEMA` keeps DuckLake's own `ducklake_*` tables in their own schema of a Postgres (or DuckDB) catalogue, so a hosted Postgres such as Supabase does not serve them over its REST API. The ATTACH Phlo runs, the dbt profile it generates and the `phlo connect` DuckDB recipe all pass it, and table history, partition and snapshot reads find the tables there.

### Security
- phlo-duckdb, phlo-ducklake: a Postgres or MySQL DuckLake catalogue whose connection string carries a password no longer writes that password into the project's generated dbt `profiles.yml`. The attach path reaches dbt as an `env_var()` reference, like the bucket keys already did (`EngineAttachment.path_is_secret`).

### Fixed
- phlo-dbt: `phlo dbt run`/`compile` and the services compile hook run dbt in the orchestrator container through `python -m phlo_dbt.exec_env`, which resolves the profile there and sets the variables it refers to before starting dbt. Before, a profile with `env_var()` credentials (a bucket data path's keys, or a password-bearing catalogue) failed in the container with "Env var required but not provided".
