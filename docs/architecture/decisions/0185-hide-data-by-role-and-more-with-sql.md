# ADR 0185: Hide data by role, and change settings, with SQL

## Status

Accepted (2026-12-24). Amends [ADR 0084](0084-access-policies-column-masks-and-row-filters.md), [ADR 0090](0090-access-policies-on-every-engine.md) and [ADR 0158](0158-change-data-and-access-with-sql.md), and builds on [ADR 0150](0150-settings-describe-themselves.md) and [ADR 0157](0157-work-in-one-role.md).

- Decision owner: Phlo project maintainers
- Applies to `access_policies`, the packages that enforce them, the Query page, notebooks and `phlo authz sql`.

## Context

`access_policies` could name users and not roles. In Observatory they did not even tell users apart: DuckDB and the read-only Trino run as Phlo, so each mask hid its column from everyone, an administrator included. That made hidden columns safe and mostly useless there.

People who know Snowflake also expect to hide a column, save a data frame and change a setting where they already write SQL.

## Decision

1. **A rule can name roles**, with `roles` and `except_roles`, next to `users` and `except_users`.
2. **Phlo tells the engine who reads.** DuckDB gets only the rules that count for the reader. The read-only Trino gets the reader's name, and marks for the rules about roles that do not apply. If nobody is known, every rule applies.
3. **`roles` counts for all the roles that someone has, `except_roles` only for those in use.** Picking another role can hide more, and never shows more than that role may see.
4. **Rules add up.** If several rules limit one person, all apply. Trino needs a rule for each combination, so a table can have at most four that name roles.
5. **Only someone from whom part of a table is hidden cannot change it.** Before, nobody could. A copy that they make holds what they can see.
6. **`SET MASK` and `SET ROW FILTER` belong to the table.** Phlo has no policies with names of their own. It tries the SQL on the table before it writes the rule, because a mask with a typing error would hide nothing.
7. **An engine says where a rule does not hold.** Without `query_auth`, the main Trino cannot tell people from services, so rules about roles hide nothing there. Phlo says so when the rule is made and on the table's page.
8. **SQL reads a data frame by its name, and the rows travel in the SQL.** The kernel has no network and no credentials, and keeps it so. The API asks it for the rows and puts them in the statement, up to about 2 MB.
9. **`ALTER LAKEHOUSE SET` does what `phlo settings set` does.** It goes through the same helper, with the same checks, and puts the old settings back if a service does not start. If the API itself has to restart, it answers first.

## Consequences

- A table can be shared with people who may see different parts of it, in one place and on both engines.
- What an administrator sees in a role is what someone with only that role sees.
- Trino reads changed rules within 15 seconds, so for that time an answer can still show what was just hidden. The first rule that names people needs a restart of the main Trino.
- Passwords, services and upgrades are not in SQL. They show a plan first, on their own pages.

## Alternatives considered

- **Named policies that are attached to columns, as Snowflake has.** Rejected: one mask for one column needs two statements and a name, and there is no list of policies to look after in a project of this size.
- **Give each person an account in Trino.** Rejected as the only way: a project without passwords could then hide nothing in Observatory.
- **Let Python write tables itself.** Rejected: the kernel would need credentials, and a second place would decide who may write.
- **Pass `SET` on to the engine.** Rejected: an engine's settings can open files and other databases.
