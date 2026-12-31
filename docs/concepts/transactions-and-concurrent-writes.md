# Transactions and concurrent writes

What does a person see when they read a table while a load is writing to it? And what happens when two loads write to the same table? In a lakehouse the answer to both is the *commit*: the one moment at which a change becomes visible.

![A load writes new files while people still read version 7. At the commit the table switches to version 8 in one step, and people who read after that see version 8.](../images/reads-during-a-write.svg)

## All or nothing

A load first writes its new files where nobody looks. Then it commits: it makes a new version of the table and moves the catalogue to it, in one step.

- Before the commit, readers see the old rows.
- After it, they see the new rows.
- If the load fails halfway, there is no commit, and the table is as it was.

A change that happens completely or not at all is called *atomic*. A query that has started keeps reading the version it started with, so its numbers agree with each other.

## An example from the shop

The shop in the [course](../learn/index.md) loads 44 items for 17 March, and one of them has a quantity of -1. How many of the 44 are in the table after that load?

None. The 43 good ones are not there either, and `phlo why` says so in its last line:

```text
Cause   ... 1 of 44 rows failed:
        quantity is not more than 0
Effect  no table commit was recorded
        in this run
```

That is easier to work with than 43 rows. The table has all of 16 March and nothing of 17 March, so every day in it is complete. After the shop has corrected the row, you load the day again and all 44 arrive at once. There is nothing to clean up first.

## Two writers at once

Say two loads both start from version 7. The first commits version 8. The second then finds that version 7 is no longer the newest, so its commit is refused.

phlo handles that for you. It reads the table again, and repeats the write on top of version 8. Adding and updating rows can be repeated safely, because each load only touches its own keys. A load that replaces the whole table is not repeated, since it would remove what the other one has just written. It fails instead, and you decide.

Checking for a conflict at the end, instead of locking the table at the start, is called *optimistic concurrency*. It works well when conflicts are rare.

## Several tables at once

Normally each table has its own commit. If a run writes three tables, someone may see the first new and the other two old.

When tables have to change together, use [write-audit-publish](write-audit-publish.md). It puts all tables of a run live in one step. It needs a lake.

## What this means for you

- You do not need to load at night to keep people out of the way.
- You can load several days at once with `phlo backfill --parallel` on Dagster. On DBOS the same option reads several days at once and writes them in order.
- Use phlo for all writes to a table. Two different programs that write to the same table can conflict in ways that neither expects.

## Further reading

*Designing Data-Intensive Applications* by Martin Kleppmann and Chris Riccomini explains transactions, and which kinds of mistake each kind of database still allows.

## Related

- [Retries without duplicates](retries-without-duplicates.md)
- [Files and table formats](files-and-table-formats.md)
