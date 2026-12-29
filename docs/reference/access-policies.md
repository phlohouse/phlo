# Limit who sees what

`access_policies` hides columns, rows or whole tables from some of the people who run queries. Without it, everyone who can run a query can read every table.

[Secure the stack](../guides/secure-the-stack.md#limit-who-sees-which-data) shows how to set it up. This page lists every key and says exactly where the rules apply.

## Hide something with SQL

An administrator can do it on the Query page, in a notebook, or with `uv run phlo authz sql`:

```sql
ALTER TABLE sales.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance;
ALTER TABLE sales.customers SET ROW FILTER region = 'EU' FOR ROLE analyst;
```

After the first, only people with the role `finance` see the addresses. After the second, analysts see only the rows for the EU.

| Statement | What it does |
| --- | --- |
| `ALTER TABLE ... ALTER COLUMN email SET MASK <sql> FOR ROLE analyst` | Shows the result of the SQL in place of the column. |
| `ALTER TABLE ... SET ROW FILTER <sql> FOR ROLE analyst` | Shows only the rows for which it is true. |
| `ALTER TABLE ... ALTER COLUMN email DROP MASK` | Shows the column again, to everyone. Add `FOR ROLE analyst` to show it only to them. |
| `ALTER TABLE ... DROP ROW FILTER` | Shows all rows again. |
| `SHOW MASKS`, `SHOW ROW FILTERS ON sales.customers` | Lists what is hidden, and from whom. |
| `SHOW PERSONAL DATA`, `SHOW PERSONAL DATA ON sales.customers` | Lists columns that [look like personal data](#find-personal-data), with the SQL that hides each. |
| `ALTER TABLE ... ALTER COLUMN email SET NOT PERSONAL DATA` | Keeps phlo from suggesting that column. `DROP NOT PERSONAL DATA` takes it back. |

`FOR` and `EXCEPT` take roles and people, as in `FOR ROLE analyst, viewer AND USER ben`. phlo writes the rule to a file in `access/tables/` and keeps your comments. On the Query page and in notebooks, it first tries the SQL on the table, so a wrong column name is refused.

## Find personal data

phlo suggests which columns to hide. It hides nothing by itself: you decide about each column.

- **In Observatory**, an administrator opens **Personal data** under **Lakehouse**. **Look at every table** reads some values of each. The tab **Who can see it** of a table has the suggestions for that table.
- **With SQL**, `SHOW PERSONAL DATA ON sales.customers` looks at one table, and `ON SCHEMA sales` lists a schema.
- **In a terminal**, `uv run phlo authz personal-data` looks at every table. Name tables or schemas to look at fewer.

For each column you then hide it, or say that it is not personal data. phlo stops suggesting it either way.

phlo goes by the column's name and by up to 1,000 rows of the table. Until it has read values, it goes by names alone. Values can also overrule a name: a column `email` with codes in it is not suggested.

| phlo looks for | By |
| --- | --- |
| Email addresses, IP addresses, phone numbers, card numbers, IBANs and UK postcodes | The values, whatever the column is called |
| Dates of birth, names of people, addresses, other postcodes, user names, bank account and national ID numbers | The name, checked against the values |
| Health, religion, salary and similar facts about a person | The name |

- **It can miss some.** A name of a person in a column `ref_2` looks like any other word, and personal data may be only in later rows. Names in other languages than English are mostly not recognised. An empty list does not prove that there is none.
- **It keeps no values.** phlo stores the kind of data and how many values fit, and shows only that. The values stay between phlo and your query engine, and no language model sees them.
- Only administrators see the suggestions. They count for tables that they may read.
- The suggested rule shows `***` in place of text and nothing in place of a number or date, to everyone except administrators. Change the roles, or the SQL, before you run it.

What is not personal data is a list beside the rules, which you can also write yourself:

```yaml
# access/tables/sales.templates.yaml
not_personal_data:
  - sales.templates.email      # schema.table.column
```

## Where the rules go

Put them in files in `access/tables/`, for example one for each table. phlo reads every `.yaml` and `.yml` file there, also in folders below it. Each file starts with the key:

```yaml
# access/tables/customers.yaml
access_policies:
  - table: sales.customers
    roles: [analyst]
    column_masks:
      email: "'***'"
```

For a few rules you can also use the same key in `phlo.yaml`. phlo puts all of them together. An error names a rule by its place in the whole list and by its table.

## Hide columns and rows

```yaml
access_policies:
  - table: sales.customers
    roles: [analyst]                   # these roles are limited
    users: [bi.reader]                 # and these people or programs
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
| `roles`, `users` | Whom the rule limits: people with one of these roles, and these people. |
| `except_roles`, `except_users` | The rule limits everyone except these. Use these two or the two above, not both. |
| `column_masks` | A column, and the SQL to show in its place. The result must have the same type as the column, and may use the table's other columns. |
| `row_filter` | A SQL condition. A limited person sees only the rows for which it is true. |
| `catalog` | Limits the rule to one catalogue. Leave it out to cover every copy of the table, including those on other branches. |

Each rule needs `column_masks`, `row_filter` or both. If several rules limit the same person, all of them apply. One table can have up to four rules that name roles.

- **`roles` counts for everyone who has the role**, also while they [work in another one](auth-and-access.md#work-in-one-role).
- **`except_roles` counts only while someone works in the role.** Someone who picks another role sees what that role sees.
- An administrator is limited like everyone else, unless a rule leaves them out.

Someone who is limited cannot change the table, and cannot [change it with SQL](../guides/change-tables-with-sql.md). A table that they make from it holds only what they can see. phlo's own loads run as `dagster` and `phlo-dagster`: leave those two out of `users`, and put them in `except_users`.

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

You need this after you edit the files. A change with SQL applies by itself.

The command stops with the key and the reason if a rule is wrong. DuckDB uses the new rules for the next query. Trino reads them within 15 seconds. The first rule that names people also needs one restart of Trino, and phlo says so. A query that is already running finishes under the old rules.

To see the result, open a table in Observatory and choose **Who can see it**. An administrator can also pick a role under their name, and look at the table as that role.

To change or take away access, edit the rules and run the command again. `GRANT` and `REVOKE` do not change these rules: they say [which tables a role may read](auth-and-access.md#change-who-may-do-what) in Observatory.

## In Observatory

phlo knows who reads on the Query page, in notebooks and in previews, and which roles they have. So each rule limits exactly whom it names, on DuckDB and on Trino. Without sign-in, everyone is the same administrator.

A notebook that runs on a timetable reads as the person who set it, in the role that it has.

## With Trino

Programs can also connect to Trino without Observatory, for example a BI tool.

- **Turn on [`query_auth`](configuration.md#query_auth).** Without passwords, anyone can use another name. Rules that name roles hide nothing there either, because Trino cannot tell people from phlo's own services. phlo says so when you add one.
- With `query_auth`, Trino does not know phlo's roles. A rule that names roles then limits every account with `access: read`, except those that it names in `except_users`.
- Observatory uses a second, read-only Trino. The lists of allowed tables do not count in Observatory, neither for reading nor for changing data with SQL: there, [the rules for roles](auth-and-access.md#rules-for-some-tables) say who may use which table.
- A limited person also cannot read a table's hidden details, such as `customers$files`, because those contain values from the columns.
- If the rules file cannot be read, Trino refuses everyone until it can.

## With DuckDB

DuckDB runs inside the API, and has no users of its own. A rule with `tables` is refused: use the rules for roles.

Write masks in DuckDB's SQL. `'***'` works in both engines. `md5()` and `left()` do not work the same way in the two.

An older version of a table, such as `AT (VERSION => 12)` in DuckDB, is read by the rules for the name that the table has now. The older version of a table that was renamed or dropped since is refused while anything is hidden from you.

## Superset

Superset reads your tables as one user, called `superset`, whoever is signed in to it. A rule with `users: [superset]` hides columns or rows from everyone in Superset:

```yaml
access_policies:
  - table: sales.customers
    users: [superset]
    column_masks:
      email: "'***'"
```

- On a puddle and a pond, Superset sends its queries to phlo's API. It has the role `analyst` there, so rules for that role apply to it too. Its token, `SUPERSET_API_TOKEN`, can read tables and nothing else.
- On a lake, Superset sends its queries to Trino, so [the rules for Trino](#with-trino) apply.
- With `compliance.regulated`, the API does not accept that token. Make a service account that may query tables, and save its token with `phlo secrets set SUPERSET_API_TOKEN`.

To hide something from only some people in Superset, use Superset's own roles.

## Quality checks

A failed check keeps some of the values that it refused. Observatory and the API show them only to someone who may query the table and from whom nothing in it is hidden. Everyone else sees how many rows failed. The same goes for the page of a [table made from files](../guides/load-files.md).

## Where the rules do not apply

| Place | What happens |
| --- | --- |
| Loads, transforms and quality checks | They read the real values. A table that a model builds is a table of its own, so give it rules too. |
| A view on Trino | It shows what the person who made it may see. Add `SECURITY INVOKER` to show each reader what they may see. Views on DuckDB always do that. |
| An error that your own code raises | Whoever may see runs can read it. Leave values out of its text. |
| `phlo duckdb query` | It reads the real values. |
| The files themselves, or the Nessie catalogue | Anyone who can open them can read everything. Protect the bucket too. |
| [Exports](../guides/export-files.md#why-use-contextselect) | A table under `exports.tables` has the masks and filters applied, even when it goes to PostgreSQL. In Python, `context.select(table, columns)` applies the rules, and a query you write yourself does not. |
| [Reports](../guides/write-reports.md) | Everybody a report is shared with sees what the person who saved it may see. |
| Tables copied to PostgreSQL with `phlo_trino.publishing` | The copy has the masks and filters in it, because Trino's rules cannot follow it there. Pass `apply_access_policies=False` to copy the real values. |
| The older table preview in the API | It refuses a protected table and points to the table's page. |

A package that adds a query engine can support these rules too: see [Plugin API](plugin-api.md#protect-tables-in-your-query-engine).
