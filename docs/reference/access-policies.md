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

To hide one kind of data in every table, such as all personal data, [use a label](#hide-everything-with-a-label) instead.

| Statement | What it does |
| --- | --- |
| `ALTER TABLE ... ALTER COLUMN email SET MASK <sql> FOR ROLE analyst` | Shows the result of the SQL in place of the column. |
| `ALTER TABLE ... SET ROW FILTER <sql> FOR ROLE analyst` | Shows only the rows for which it is true. |
| `ALTER TABLE ... ALTER COLUMN email DROP MASK` | Shows the column again, to everyone. Add `FOR ROLE analyst` to show it only to them. |
| `ALTER TABLE ... DROP ROW FILTER` | Shows all rows again. |
| `SHOW MASKS`, `SHOW ROW FILTERS ON sales.customers` | Lists what is hidden, and from whom. |
| `ALTER TABLE ... ALTER COLUMN email SET LABEL personal` | Gives the column a label. `DROP LABEL personal` takes it away. |
| `ALTER LABEL personal HIDE EXCEPT ROLE admin` | Hides every column with the label, and all that is made from them. |
| `ALTER LABEL personal SHOW` | Takes that rule away, so everyone sees those columns again. If a rule hides them `FOR ROLE support, viewer`, then `SHOW FOR ROLE support` takes only that role out. |
| `SHOW LABELS`, `SHOW LABELS ON sales.customers` | Lists the columns with a label, where each has it from, and from whom it is hidden. |
| `SHOW PERSONAL DATA`, `SHOW PERSONAL DATA ON sales.customers` | Lists columns that [look like personal data](#find-personal-data), with the SQL that hides each. |
| `ALTER TABLE ... ALTER COLUMN email SET NOT PERSONAL DATA` | Keeps phlo from suggesting that column. `DROP NOT PERSONAL DATA` takes it back. |

`FOR` and `EXCEPT` take roles and people, as in `FOR ROLE analyst, viewer AND USER ben`. phlo writes the rule to a file in `access/tables/` and keeps your comments. On the Query page and in notebooks, it first tries the SQL on the table, so a wrong column name is refused.

## Hide everything with a label

A label says what is in a column. One rule then hides every column that has it:

```sql
ALTER TABLE raw.customers ALTER COLUMN name SET LABEL personal;
ALTER LABEL personal HIDE EXCEPT ROLE admin;
```

Now only administrators see the values in `raw.customers.name`. The same is true for the columns that your models make from it, whatever their names are:

```sql
-- gold.mailing_list: greeting is hidden, and city is not
select customer_id, 'Dear ' || name as greeting, city
from raw.customers
```

You do this only once. A model that you add next month is covered before its table exists. `SHOW LABELS` shows where each label comes from:

```text
table              column    label     made_from           hidden_from
gold.mailing_list  greeting  personal  raw.customers.name  everyone except role admin
raw.customers      name      personal  -                   everyone except role admin
```

A label by itself hides nothing. You choose the names of labels. Use small letters, digits, `_` and `-`, as in `salary` or `health`. [Personal data](#find-personal-data) uses the label `personal`.

In files, labels go under their own key:

```yaml
# access/labels.yaml
labels:
  - table: raw.customers
    columns:
      name: personal
      notes: [personal, health]     # a column can have several

access_policies:
  - label: personal                 # in place of a table
    except_roles: [admin]
```

### Stop a label on the way

Sometimes the result of a model is no longer personal data. An example is a column with only the year from a date of birth. Tell phlo this for that column:

```sql
ALTER TABLE gold.ages ALTER COLUMN birth_year DROP LABEL personal;
```

phlo writes this under `without`. Columns that are made from that column then do not get the label either.

```yaml
labels:
  - table: gold.ages
    without: {birth_year: personal}
```

phlo does not decide this for you: `length(name)` keeps the label until you remove it. The only exception is `count(name)`, which never gets the label, because a count of rows says nothing about any one row.

### What phlo follows

phlo reads the SQL of your models, in dbt and in phlo-transform. It follows renamed columns, `*`, joins, subqueries and macros. A column that is only used in `where`, `join` or `group by`, to decide which rows there are, does not pass its label on.

phlo cannot follow some models: those in Python, and those whose SQL depends on what is in the database. For these, phlo gives the label to columns with the same name, and tells you that it did this. `SHOW LABELS`, the Personal data page and the table's own page name these tables and give the reason. Check these tables yourself, and label their columns.

- **Python assets**, the ones you write with phlo and not as a dbt model, are not followed at all, and phlo cannot name them. If a Python asset reads a table with labels and writes a second table, label the columns of the second table yourself.
- **After you change a model, its table still has the old column** until you build it again. The old column stays hidden until then. But if a column keeps its name and now holds different data, build the table right away: phlo already uses the new meaning.
- **Build with phlo.** Before a build, phlo tells Trino about new columns, and waits up to 12 seconds for Trino. If you run `dbt` yourself, run `uv run phlo services init` first.
- **A column's own mask has priority.** If a column also has its own mask for the same people, they see the result of that mask, not an empty value.

If phlo cannot read your models at all, it shows the data to nobody and builds nothing until you fix them, because it cannot tell what to hide.

## Find personal data

phlo suggests which columns to hide. It hides nothing by itself: you decide about each column.

- **In Observatory**, an administrator opens **Personal data** under **Lakehouse**. **Look at every table** reads some values of each. The tab **Who can see it** of a table has the suggestions for that table.
- **With SQL**, `SHOW PERSONAL DATA ON sales.customers` looks at one table, and `ON SCHEMA sales` lists a schema.
- **In a terminal**, `uv run phlo authz personal-data` looks at every table. Name tables or schemas to look at fewer.

Then, for each column, you either give it the label `personal` or say that it is not personal data. In both cases, phlo stops suggesting the column. After a label, it also stops suggesting columns that models make from it. The first time you give a column the label, phlo also offers the rule that [hides everything with the label](#hide-everything-with-a-label).

phlo goes by the column's name and by up to 1,000 rows of the table. Until it has read values, it goes by names alone. Values can also overrule a name: a column `email` with codes in it is not suggested.

| phlo looks for | By |
| --- | --- |
| Email addresses, IP addresses, phone numbers, card numbers, IBANs and UK postcodes | The values, whatever the column is called |
| Dates of birth, names of people, addresses, other postcodes, user names, bank account and national ID numbers | The name, checked against the values |
| Health, religion, salary and similar facts about a person | The name |

- **It can miss some.** A name of a person in a column `ref_2` looks like any other word, and personal data may be only in later rows. Names in other languages than English are mostly not recognised. An empty list does not prove that there is none.
- **It keeps no values.** phlo stores the kind of data and how many values fit, and shows only that. The values stay between phlo and your query engine, and no language model sees them.
- Only administrators see the suggestions. They count for tables that they may read.
- The suggested rule hides the columns from everyone except administrators. Change the roles before you run it.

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
| `label` | In place of `table`: [every column with this label](#hide-everything-with-a-label). Such a rule names at least one role, and can name people too. |
| `roles`, `users` | Whom the rule limits: people with one of these roles, and these people. |
| `except_roles`, `except_users` | The rule limits everyone except these. Use these two or the two above, not both. |
| `column_masks` | A column, and the SQL to show in its place. The result must have the same type as the column, and may use the table's other columns. |
| `row_filter` | A SQL condition. A limited person sees only the rows for which it is true. |
| `catalog` | Limits the rule to one catalogue. Leave it out to cover every copy of the table, including those on other branches. |

Each rule about a table needs `column_masks`, `row_filter` or both. If several rules limit the same person, all of them apply. One table can have up to four rules that name roles.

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

- **Where people [sign in to Trino](../guides/secure-the-stack.md#sign-in-for-the-query-engine), they get the same answer as in Observatory.** Each person sees the tables that their role may read, with the same columns and rows hidden. `phlo services init --auth` turns this on.
- **Without sign-in to Trino, rules that name roles hide nothing there**, because Trino cannot tell who someone is, and anyone can use another name. phlo says so when you add a rule, and next to the table in Observatory.
- An account for a program, under [`query_auth.users`](configuration.md#query_auth), can have a role in `access/roles.yaml` too. Without a role, each rule that names roles limits the account, unless the rule lists the account in `except_users`.
- If part of a table is hidden from someone, they cannot change that table.
- Observatory uses a second, read-only Trino. A list of allowed tables counts there too: someone on a list may query only tables that both the list and [their role](auth-and-access.md#rules-for-some-tables) allow, and can change none.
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
- With `regulated: true`, the API does not accept that token. Make a service account that may query tables, and save its token with `phlo secrets set SUPERSET_API_TOKEN`.

To hide something from only some people in Superset, use Superset's own roles.

## Quality checks

A failed check keeps some of the values that it refused. Observatory and the API show them only to someone who may query the table and from whom nothing in it is hidden. Everyone else sees how many rows failed. The same goes for the page of a [table made from files](../guides/load-files.md).

## Where the rules do not apply

| Place | What happens |
| --- | --- |
| Loads, transforms and quality checks | They read the real values. A table that a model builds is a table of its own: a mask or a filter does not follow, so give it rules too, or [use a label](#hide-everything-with-a-label), which does. |
| A view on Trino | It shows what the person who made it may see. Add `SECURITY INVOKER` to show each reader what they may see. Views on DuckDB always do that. |
| An error that your own code raises | Whoever may see runs can read it. Leave values out of its text. |
| `phlo duckdb query` | It reads the real values. |
| The files themselves, or the Nessie catalogue | Anyone who can open them can read everything. Protect the bucket too. |
| [Exports](../guides/export-files.md#why-use-contextselect) | A table under `exports.tables` has the masks and filters applied, even when it goes to PostgreSQL. In Python, `context.select(table, columns)` applies the rules, and a query you write yourself does not. |
| [Reports](../guides/write-reports.md) | Everybody a report is shared with sees what the person who saved it may see. |
| Tables copied to PostgreSQL with `phlo_trino.publishing` | The copy has the masks and filters in it, because Trino's rules cannot follow it there. Pass `apply_access_policies=False` to copy the real values. |
| The older table preview in the API | It refuses a protected table and points to the table's page. |

A package that adds a query engine can support these rules too: see [Plugin API](plugin-api.md#protect-tables-in-your-query-engine).

### Copies made before a rule

An export, or a table copied to PostgreSQL, keeps the data it had on the day it was made. When you hide something later, phlo names each copy that still shows it, and the command that makes the copy again:

```text
The export orders was made on 2027-01-02, before the current rules for email in gold.orders. To make it again, run phlo run orders. Its earlier files stay until someone deletes them.
```

You see this after `phlo authz sql` and `phlo authz sync`, and on the **Who can see it** tab of the table. Until you make the copy again, whoever has it can read the old values. Delete the earlier files yourself, in `.phlo/exports/` and wherever you sent them.

phlo keeps track of exports under `exports.tables`, exports that read with `context.select`, and tables copied with `phlo_trino.publishing`. It does not know about a file that your own query wrote. phlo records each copy in `.phlo/copies/`. If you delete a copy for good, also delete the file in `.phlo/copies/` that names it.
