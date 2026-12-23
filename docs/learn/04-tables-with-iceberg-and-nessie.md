# Tables with Iceberg and Nessie

Your rows are in a table called `raw.events`. This page looks at what that table is made of, how to see what it looked like before, and how to try a change without touching the real thing.

## A table is a set of files

Phlo stores rows in files. On your machine, MinIO keeps them, in the same way as a cloud service like Amazon S3 would. Files are cheap to keep and many programs can read them.

But a folder of files is not yet a table. Which files belong to it? What are the columns? What if you read while someone else is halfway through writing?

**Iceberg** answers that. It keeps a small index next to the files that says: at this moment, the table has these columns and consists of these files. When a run adds rows, it writes new files, then makes a new index and switches to it in one step. A reader sees the table before the change or after it, never something in between.

**Nessie** keeps the list of tables and where each one's index is. That list is called a catalog. **Trino** asks Nessie where the table is, then reads the files and answers your query.

![A catalogue points at version 3 of raw.orders. Version 1 uses file A, version 2 uses files A and B, and version 3 uses files A, C and D.](../images/table-versions.svg)

## The table remembers

Every run that changes the table makes a new version, and the old ones are still there:

```bash
uv run phlo tables history raw.events
```

```text
Commit     Written               Operation   Added Files   Removed Files   Rows
a15eea13   2026-12-22 21:13:35   append      1             0                  4
d765dd89   2026-12-22 21:12:53   append      1             0                  2
```

The newest is at the top. The code under `Commit` names the version. You need it in a moment.

## Try a change on a branch

Say you want to delete some rows, but you are not sure. You could copy the table first. With Nessie there is a quicker way: a **branch**. If you know branches from git, this is the same idea for tables. A branch starts as a copy of everything, but takes no extra space, because it uses the same files until you change something.

![The branches main and dev share file A. After two rows are deleted on dev, its table uses file C in place of file B, while main still has all six rows.](../images/branch-of-a-table.svg)

Your project came with a branch called `dev`, made before there were any tables. Replace it with a new one, so that it has the table you see now:

```bash
uv run phlo branch delete dev
uv run phlo branch create dev
```

Delete rows on it:

```bash
uv run phlo trino --catalog iceberg_dev --execute "delete from raw.events where name = 'beta'"
```

In Trino, `iceberg_dev` is the `dev` branch and `iceberg` is the real thing, which is called `main`. Count the rows in both:

```bash
uv run phlo trino query "select count(*) from iceberg_dev.raw.events"
uv run phlo trino query "select count(*) from iceberg.raw.events"
```

The branch has fewer. The real table has not changed. See what would happen if you kept the change:

```bash
uv run phlo branch merge dev --dry-run
```

It says that `raw.events` would change. Without `--dry-run`, it would make that change on the real table. This time, throw it away:

```bash
uv run phlo branch delete dev
```

Phlo can do this for every run by itself: write to a branch, check the result, and merge only if it is good. That is called [write-audit-publish](../concepts/write-audit-publish.md).

## Look at an old version

A branch can also start from an earlier version. Take a commit from the history, and put it after `main@`:

```bash
uv run phlo branch create dev --from main@d765dd89
uv run phlo trino query "select count(*) from iceberg_dev.raw.events"
```

You see the table as it was then. This is useful when someone asks why a number was different last week, or when you want to compare before and after a mistake.

Old versions take up space, so [maintenance](../guides/maintain-a-table.md) deletes them after a while. After that you can no longer read them.

## If something goes wrong

| You see | Do this |
| --- | --- |
| `Catalog ... not found` | Put the catalog first: `iceberg.raw.events`. |
| A table seems to be missing | You may be looking at another branch. `uv run phlo branch list` shows them. |
| A merge is refused | The table changed on both branches. Make a new branch and do the change again. |

## More about the idea

[Files and table formats](../concepts/files-and-table-formats.md), [Transactions and concurrent writes](../concepts/transactions-and-concurrent-writes.md) and [Warehouses, lakes and lakehouses](../concepts/warehouses-lakes-and-lakehouses.md).

## Next

[Orchestration with Dagster](05-orchestration-with-dagster.md) looks at what runs all this. For more about branches, see [Manage catalog branches](../guides/manage-catalog-branches-and-migrations.md).
