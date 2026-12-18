### Added
- phlo-ducklake: `DUCKLAKE_METADATA_SCHEMA` keeps DuckLake's own `ducklake_*` tables in their own schema of a Postgres (or DuckDB) catalogue, so a hosted Postgres such as Supabase does not serve them over its REST API. The ATTACH Phlo runs, the dbt profile it generates and the `phlo connect` DuckDB recipe all pass it, and table history, partition and snapshot reads find the tables there.

### Security
- phlo-duckdb, phlo-ducklake: a Postgres or MySQL DuckLake catalogue whose connection string carries a password no longer writes that password into the project's generated dbt `profiles.yml`. The attach path reaches dbt as an `env_var()` reference, like the bucket keys already did (`EngineAttachment.path_is_secret`).
