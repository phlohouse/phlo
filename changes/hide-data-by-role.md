### Added
- phlo, phlo-duckdb, phlo-trino: `access_policies` can name `roles` and `except_roles`, and several of them can limit the same person (ADR 0185)
- phlo, phlo-api: hide columns and rows with SQL, such as `ALTER TABLE sales.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance`, and list what is hidden with `SHOW MASKS`, on the Query page, in notebooks and with `phlo authz sql`
- phlo-api, phlo-duckdb, phlo-trino: SQL in a notebook can save a data frame by its name, as in `CREATE TABLE scratch.scores AS SELECT * FROM scores`
- phlo-api: `SHOW SETTINGS` and `ALTER LAKEHOUSE SET timezone = 'Europe/London'` show and change the settings with SQL

### Changed
- phlo-duckdb, phlo-trino: on the Query page, in notebooks and in previews, `access_policies` hide data only from the people that they name, and no longer from everyone
- phlo-api: people from whom nothing is hidden can change a table with `access_policies`
- phlo-observatory: **Who can see it** says what is hidden from whom, and from you

### Fixed
- phlo: `phlo settings set` and `phlo services restart` restart services that `phlo services start --native` runs as processes
