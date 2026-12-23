# Transactions and concurrent writes

What does a person see when they read a table while a load is writing to it? And what happens when two loads write to the same table? In a lakehouse the answer to both is the *commit*: the one moment at which a change becomes visible.

![A load writes new files while people still read version 7. At the commit the table switches to version 8 in one step, and people who read after that see version 8.](../images/reads-during-a-write.svg)

## All or nothing

A load first writes its new files where nobody looks. Then it commits: it makes a new version of the table and moves the catalogue to it, in one step.

- Before the commit, readers see the old rows.
- After it, they see the new rows.
- If the load fails halfway, there is no commit, and the table is as it was.

A change that happens completely or not at all is called *atomic*. A query that has started keeps reading the version it started with, so its numbers agree with each other.

## Two writers at once

Say two loads both start from version 7. The first commits version 8. The second then finds that version 7 is no longer the newest, so its commit is refused.

Phlo handles that for you. It reads the table again, and repeats the write on top of version 8. Adding and updating rows can be repeated safely, because each load only touches its own keys. A load that replaces the whole table is not repeated, since it would remove what the other one has just written. It fails instead, and you decide.

Checking for a conflict at the end, instead of locking the table at the start, is called *optimistic concurrency*. It works well when conflicts are rare.

## Several tables at once

Normally each table has its own commit. If a run writes three tables, someone may see the first new and the other two old.

When tables have to change together, use [write-audit-publish](write-audit-publish.md). It publishes all tables of a run in one step. It needs the `lake` stack.

## What this means for you

- You do not need to load at night to keep people out of the way.
- You can load several days at once with `phlo backfill --parallel`.
- Use Phlo for all writes to a table. Two different programs that write to the same table can conflict in ways that neither expects.

## Further reading

*Designing Data-Intensive Applications* by Martin Kleppmann and Chris Riccomini explains transactions, and which kinds of mistake each kind of database still allows.

## Related

- [Retries without duplicates](retries-without-duplicates.md)
- [Files and table formats](files-and-table-formats.md)
