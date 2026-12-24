# Limit who sees what

`access_policies` hides columns, rows or whole tables from some of the people who run queries. Without it, everyone who can run a query can read every table.

[Secure the stack](../guides/secure-the-stack.md#limit-who-sees-which-data) shows how to set it up. This page lists every key and says exactly where the rules apply.

## Where the rules go

Put them in files in `access/tables/`, for example one for each table. Phlo reads every `.yaml` and `.yml` file there, also in folders below it. Each file starts with the key:

```yaml
# access/tables/customers.yaml
access_policies:
  - table: sales.customers
    users: [analyst]
    column_masks:
      email: "'***'"
```

For a few rules you can also use the same key in `phlo.yaml`. Phlo puts all of them together. An error names a rule by its place in the whole list and by its table.

## Hide columns and rows

```yaml
access_policies:
  - table: sales.customers
    users: [analyst, bi.reader]        # these users are limited
    column_masks:
      email: "'***'"
      ssn: to_hex(sha256(to_utf8(ssn)))
    row_filter: "region = 'EU'"
  - table: sales.orders
    except_users: [dagster, phlo-dagster, admin]   # everyone else is limited
    row_filter: "NOT is_internal"
```

| Key | Meaning |
| --- | --- |
| `table` | The table, as `schema.table`. |
| `users` | The people the rule limits. Use this or `except_users`, not both. |
| `except_users` | The rule limits everyone except these people. |
| `column_masks` | A column, and the SQL to show in its place. The result must have the same type as the column, and may use the table's other columns. |
| `row_filter` | A SQL condition. A limited person sees only the rows for which it is true. |
| `catalog` | Limits the rule to one catalogue. Leave it out to cover every copy of the table, including those on other branches. |

Each rule needs `column_masks`, `row_filter` or both. Two rules for the same person and table are refused, because the query engine would apply only the first.

A limited person cannot write to the table. In Observatory nobody can [change it with SQL](../guides/change-tables-with-sql.md). Phlo's own loads run as `dagster` and `phlo-dagster`: leave those two out of `users`, and put them in `except_users`.

## Allow only some tables

Use `tables` to let a person read a few tables and nothing else:

```yaml
access_policies:
  - users: [consumer_a]
    tables: [marts.orders, reporting.*]   # a table, or everything in a schema
```

A table that you add later stays closed to them until you list it. Masks and filters still apply to the tables they may read. People whom no such rule names are not affected.

To take away a person's last table, keep the rule and empty the list:

```yaml
access_policies:
  - {users: [analyst_a], tables: []}
```

Do not delete the rule. Without one, the person can read every table again. `phlo services init` and `phlo doctor --security` warn when a user with read access has no rule but others do.

## Apply and check the rules

```bash
uv run phlo services init
```

This stops with the key and the reason if a rule is wrong. Trino reads the new rules within 10 seconds, without a restart. A query that is already running finishes under the old rules.

To see the result, open a table in Observatory and choose **Who can see it**.

To change or take away access, edit the rules and run the command again. `GRANT` and `REVOKE` do not change these rules: they say [which tables a role may read](auth-and-access.md#change-who-may-do-what) in Observatory.

## With Trino

- **The rules trust the user name.** Without passwords, anyone can use another name. Turn on [`query_auth`](configuration.md#query_auth) so that names are proven.
- Only users can be named, not groups or roles.
- Observatory's Query page and notebooks use a second, read-only Trino. It runs as Phlo, not as the person, so there **every** mask and filter applies to everyone. The lists of allowed tables do not count in Observatory, neither for reading nor for changing data with SQL: there, [the rules for roles](auth-and-access.md#rules-for-some-tables) say who may use which table.
- A limited person also cannot read a table's hidden details, such as `customers$files`, because those contain values from the columns.
- If the rules file cannot be read, Trino refuses everyone until it can.

## With DuckDB

DuckDB has no users. Every mask and filter applies to everyone who reads through Observatory: the Query page, notebooks and previews. `users` and `except_users` make no difference, and a rule with `tables` is refused.

Restart the API for a change to apply:

```bash
uv run phlo services restart phlo-api
```

Write masks in DuckDB's SQL. `'***'` works in both engines. `md5()` and `left()` do not work the same way in the two.

## Where the rules do not apply

| Place | What happens |
| --- | --- |
| Loads, transforms and quality checks | They read the real values. |
| `phlo duckdb query` | It reads the real values. |
| The files themselves, or the Nessie catalogue | Anyone who can open them can read everything. Protect the bucket too. |
| [Exports](../guides/export-files.md#why-use-contextselect) | `context.select(table, columns)` applies the rules. A query you write yourself does not. |
| Tables copied to PostgreSQL with `phlo_trino.publishing` | The copy has the masks and filters in it, because Trino's rules cannot follow it there. Pass `apply_access_policies=False` to copy the real values. |
| The older table preview in the API | It refuses a protected table and points to the table's page. |

A package that adds a query engine can support these rules too: see [Plugin API](plugin-api.md#protect-tables-in-your-query-engine).
