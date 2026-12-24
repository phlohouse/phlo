# Change tables with SQL

You can change data where you query it: on the Query page and in the SQL cells of a notebook. Use it for a quick fix, a small list that nobody loads, or a table to try something with. For a table that has to stay up to date, [write a model](change-a-model.md) instead.

## Run a change

Open the Query page in Observatory and run SQL that changes something:

```sql
CREATE TABLE gold.budget AS
SELECT DISTINCT category, 100 AS amount FROM gold.dim_products;
```

The answer says what was done and how many rows changed. These work, one at a time:

| For | Statements |
| --- | --- |
| Rows | `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE` |
| Tables, views and schemas | `CREATE`, `ALTER`, `DROP` |

A change goes to the environment that you have open. It cannot read or write files, attach another database, or change a setting of the engine.

## Save a data frame

In a notebook, SQL can read a data frame from a Python cell by its name:

```sql
CREATE TABLE scratch.scores AS SELECT * FROM scores;
```

`INSERT INTO ... SELECT` and `MERGE ... USING` work in the same way. Phlo sends the rows with the SQL, so this is for small tables: about 2 MB of text. Write a [load](ingest-data.md) for more.

## After a change

- **Checks.** If the table has [checks](add-quality-checks.md), they run on it, and the page shows which failed.
- **Going back.** Choose **Go back to the version before** under the answer. The table's **History** also lists the change, with the name of the person.
- **Keeping it.** If nothing in the project writes the table, choose **Make it a model** to have Phlo build it from now on.

Phlo tells you when a model or a load writes the same table, because its next run can replace what you changed.

## Who can change what

The role decides. At the start, administrators and developers can change every table, and nobody else can change any. An administrator can give a role more:

```sql
GRANT WRITE ON SCHEMA scratch TO ROLE analyst;
```

If you have several roles, `USE ROLE analyst;` works with only that one. An administrator can use it to try what a role may do. `USE ROLE ALL;` goes back. See [Work in one role](../reference/auth-and-access.md#work-in-one-role).

[Change who may do what](../reference/auth-and-access.md#change-who-may-do-what) lists all of these statements. Without sign-in, everyone can change every table.

Nobody can change a table this way if it needs [approval](../reference/python-api.md) before it is published. And if [some of its columns or rows are hidden](../reference/access-policies.md) from you, you cannot change it, because a change could show what is hidden.

## On each stack

| Stack | Where a change runs |
| --- | --- |
| Puddle and pond | In DuckDB, inside the API. While a load writes, the change waits for its turn. |
| Lake | In the main Trino, in the name of the person who asks, on the branch of the open environment. Queries still use the read-only Trino. |

On a lake with [`query_auth`](../reference/configuration.md#query_auth), the API has an account of its own that may act for the people who use it.

## Related

- [Use notebooks](use-notebooks.md)
- [Put a table back](maintain-a-table.md)
