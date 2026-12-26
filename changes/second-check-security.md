### Changed
- phlo-api: trying a change to a model takes `asset.execute`, because a try runs the changed SQL
  with the rights of the pipelines. Someone without it writes the change and asks for a review, and
  Observatory offers a reviewer to try it.
- phlo: `access/roles.yaml` is refused when it has a block that phlo does not know, such as a
  misspelt `subjects`. Such a block used to give nobody its roles, without a word.

### Security
- phlo-duckdb: `access_policies` hold for what follows a table's name in a query, such as `PIVOT`,
  and for older versions of a table that was renamed or dropped since, which are refused.
- phlo-api: the values that a check refused, and what is in the files behind a table, are shown
  only to people who may query that table and from whom nothing in it is hidden. Others see counts.
  `access_policies` that name the only tables of a person hold for this too.
- phlo: `pii` also covers fields of the rows inside a list, as in `contacts__email`.
- phlo: passwords, keys and tokens are taken out of errors and logs in more of the ways that SQL,
  command lines, connection strings and web addresses write them.
- phlo-api, phlo-dagster: the audit log names the roles that someone has in the project, and not
  the groups of the sign-in service.

### Fixed
- phlo-duckdb: `SUMMARIZE` and `DESCRIBE` of a table with hidden columns or rows work, and so does a
  join in brackets with one.
- phlo: a change can be tried in a project that keeps settings in `access/tables/`, `contracts/` or
  other files that `phlo.yaml` and `phlo.toml` include.
- phlo: a job on the host that fails says why, also when its command ran another one.
