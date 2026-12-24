# ADR 0158: Change data and access with SQL

## Status

Accepted (2026-12-24). Amends [ADR 0088](0088-read-only-query-per-engine.md), [ADR 0091](0091-query-page-on-any-engine.md) and [ADR 0175](0175-notebooks-run-on-jupyter-kernels-in-their-own-host.md), and builds on [ADR 0156](0156-settings-in-more-than-one-file.md) and [ADR 0157](0157-work-in-one-role.md).

- Decision owner: Phlo project maintainers
- Applies to the Query page, SQL cells in notebooks, the People page, `phlo authz`, and the packages that bring a query engine.

## Context

The Query page and SQL cells could only read, for everyone, an administrator included. That was a safe first version. People who know Snowflake expect that their role decides, and used other tools for a small fix or a table to try something with.

Roles had two homes. `roles.yaml` was one. The People page kept the other in PostgreSQL, where it won over the file for the same person, so nobody could read in one place who may do what. Nor was a change there part of the project's history.

## Decision

1. **The role decides whether SQL may change a table.** The right is `dataset.write`, and it is checked for each table that the statement changes. The tables that it reads are checked as in a query.
2. **Queries keep the read-only path.** Only a statement that changes something takes another one. An engine says that it has one with the `sql_write` capability. Without it, the engine only reads.
3. **Phlo decides from the parsed SQL, and refuses what it cannot parse.** Files, settings and other databases stay closed, in the engine too.
4. **A change is recorded, and can be undone.** The table's new version holds the person's name. Its checks run after the change and do not block it. Tables that need approval are refused, since a change would go around it.
5. **A table with hidden columns or rows cannot be changed.** An `UPDATE` with a condition on a hidden column would tell what is in it.
6. **SQL about access is Phlo's own.** Phlo reads `CREATE ROLE`, `GRANT` and the like itself, and no engine sees them. The People page, notebooks and `phlo authz sql` send the same statements.
7. **The files in `access/` are the only place for roles.** The statements edit them and keep comments. The members and invitations in PostgreSQL are gone. PostgreSQL keeps only the tokens of programs, and signatures.
8. **For someone named in `roles.yaml`, only that file counts.** Someone who is not named gets roles from their groups. Otherwise a role that was taken away could come back through a group.
9. **The host helper writes the files.** The API cannot write to the project. It works out the change first, to refuse early, and the helper works it out again before it writes.

## Consequences

- A change with SQL is not in Git and has no lineage. That is why Phlo offers to make a model of it, and says when a model or a load can overwrite it.
- Whoever can change a table can break it for others. Rules start with administrators and developers only.
- A grant in Phlo does not reach accounts that connect to Trino directly. `query_auth` and `access_policies` limit those.
- On a deployed lakehouse, a change of access is a change of a file. `changes.commit` commits it.
- An invitation proved that somebody owned an email address. Now the sign-in service is trusted for that, and an address that it calls not verified does not count.

## Alternatives considered

- **Pass `GRANT` on to the engine.** Rejected: DuckDB has no users, and Trino's rights would be a third place that says who may do what.
- **Keep roles in PostgreSQL and drop the file.** Rejected: a project can run without PostgreSQL, a review cannot cover a database, and the history of a file shows who changed what.
- **Run a table's checks before the change is kept.** Rejected for now: DuckLake and Iceberg would each need a hidden branch, and going back does the same job for a small change.
- **Separate rights to insert, update and delete.** Rejected: Phlo has one right to write. A `GRANT INSERT` that also allowed `DELETE` would mislead, so it is refused.
