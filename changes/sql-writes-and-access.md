### Added
- phlo-observatory, phlo-api: the Query page and SQL cells in notebooks can change tables, when your role lets you; afterwards the table's checks run, and you can go back to the version before or make the table a model (ADR 0158)
- phlo, phlo-duckdb, phlo-trino: query engines declare the `sql_write` capability to take changes; DuckDB and Trino do
- phlo-observatory, phlo-api: SQL for access, such as `CREATE ROLE`, `GRANT SELECT ON SCHEMA gold TO ROLE finance`, `GRANT ROLE finance TO USER carla` and `SHOW GRANTS`, on the Query page and in notebooks
- phlo: `phlo authz sql` runs the same statements from a terminal
- phlo-observatory: People and access adds people, makes roles and chooses their tables, and shows the SQL for each

### Changed
- phlo-api: roles are only in `access/roles.yaml`, and a change to the files in `access/` applies without a restart
- phlo: someone who is in `roles.yaml` has exactly the roles that it gives them, whatever groups they are in, and can be in it by email address
- phlo: analysts can run notebooks, in projects that get the starting rules from now on

### Removed
- phlo-api, phlo-observatory: invitations and the members kept in the database; give someone a role by their email address instead
- phlo: `phlo authz identity`, which `phlo authz sql` replaces

### Fixed
- phlo-trino: the Query page can read views on a lake
- phlo-trino: the read-only Trino uses changed access rules without a restart
- phlo-api: a rule that names a catalogue also counts on the Query page
