# Adopt an existing history table

A history table keeps every version of a thing that changes, such as each price a product has had. Phlo writes one when you set `merge_strategy="history"`: see [Control how rows are written](../guides/control-how-rows-are-written.md).

This guide is for a table that you already have. If another program filled it, Phlo refuses to add history to it, because it does not know which columns say *what* a row is about and *which version* it is. Here you tell it, Phlo checks that the rows agree, and then marks the table. That is called adopting it.

Adopting never changes, removes or repairs a row. If you do not have such a table, you do not need this guide.

## Before you start

- The table is an Iceberg table, and rows were only ever added to it.
- Your project has `phlo-iceberg`. The default stack includes it.
- You can stop the programs that write to the table for a while.
- Practise on a [branch](../guides/manage-catalog-branches-and-migrations.md), not on `main`. The examples use one called `migration`.

## 1. Choose the columns

You need three kinds:

| Column | What it says | Example |
| --- | --- | --- |
| Entity | What the row is about | `product_id` |
| Version | Which version of it. It has to be unique only within one entity. | `revision` |
| Payload | The values that belong to that version | `price`, `currency` |

Leave out columns about the loading itself, such as the time a row arrived.

Instead of payload columns you can name one column with a hash: a short code that the old program worked out from the values. Phlo then compares the codes and trusts that they are right. If you do not know how they were made, use the payload columns.

Phlo compares values exactly as stored. `Blue` and `blue` differ, and so do two JSON texts with the same content and different spaces. Two empty values count as equal.

## 2. Check the table

This reads the table and changes nothing. Save it as `check_history.py` in your project's folder, with your own table, branch and columns:

```python
import json
from pathlib import Path

from phlo.capabilities.history import HistoryPolicy
from phlo_iceberg.history_adoption import validate_history_adoption

policy = HistoryPolicy("entity_id", "version_id", ("payload",))
report = validate_history_adoption("raw.events", policy, ref="migration")
Path("history-validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(report["compatible"], report["rows_scanned"], report["issues"])
```

Run it:

```bash
uv run python check_history.py
```

It prints `True` if you can go on. If it prints `False`, the list after it says why:

| Reason | What to do |
| --- | --- |
| A column is missing, or has a type that cannot be a key | Correct the names in the script. |
| An entity, version or hash is empty | [Make a corrected copy](#if-the-table-cannot-be-adopted). |
| Two rows have the same entity and version but different values | [Make a corrected copy](#if-the-table-cannot-be-adopted). |

Two rows that are exactly the same are fine. Both stay in the table.

An error instead of `True` or `False` means that the table could not be read. That is not a result, so try again.

Keep `history-validation.json`. The next step needs it.

> The check writes temporary files with values from your table, and removes them when it ends. If you had to kill it, delete the folders named `phlo-history-*` in your temporary folder.

## 3. Adopt the table

First:

1. Stop everything that writes to the table or changes it, including maintenance. This is important: Phlo cannot notice every change that another program makes at the same moment.
2. [Make a backup](../guides/back-up-and-restore.md).

Add this to the end of the script. Choose an `operation_id` that you have not used before, and write it down. You need it if the connection drops.

```python
from phlo_iceberg.history_adoption import adopt_history_table

receipt = adopt_history_table(
    "raw.events",
    policy,
    ref="migration",
    expected_metadata_location=report["metadata_location"],
    operation_id="events-history-adoption-2026-10-19",
    operator="data-platform",
    reason="Replace the legacy append-only writer after contract review",
)
Path("history-adoption.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
```

Run it again. Phlo repeats the whole check, then marks the table in one step. If the table has changed since the check, it stops without marking it.

The receipt says who did it, why and when. Keep it. It is also stored in the table.

You can adopt a table only once. You cannot choose other columns later.

## 4. Test it

Do this before you let anything write to the table again:

1. **Compare the rows** with what was there before. Nothing should be different.
2. **Load a version that is already there.** Phlo should skip it and add no rows.
3. On another branch, **load a new version**. Exactly one row should be added.
4. On that branch, **load a version that is there, with other values**. Phlo should refuse with `HistoryConflictError`.

Then merge the branch, and let Phlo write to the table with `merge_strategy="history"`. Do not start the old program again. It does not know the rules. Keep the backup until you are sure.

## If it was interrupted

Do not start the other programs yet, and do not try again with a new `operation_id`.

| What happened | What to do |
| --- | --- |
| The check failed, or the script stopped before the end | The table is not marked. Start again at step 2. |
| `CommitFailedException`, or a message that the table changed | Another program wrote to it. Find out which, stop it, and start again at step 2. |
| `HistoryCommitUnknownError`, or the script was killed | It may or may not have worked. Call `adopt_history_table` again with the **same** operation id, columns and `expected_metadata_location`, which you find in `history-validation.json`. |

In the last case, if the table was already marked, you get the same receipt and nothing happens twice. If it was not, Phlo checks and marks it now. If you get an error about another receipt or other columns, stop and find out who adopted the table.

Going back to an older snapshot does not undo an adoption. The mark stays. To undo it, [restore the backup](../guides/back-up-and-restore.md).

## If the table cannot be adopted

Leave it as it is, and make a corrected copy:

1. Keep the old table and the report.
2. For each problem in the report, find out what is right, from the place where the data came from. Do not simply delete one of two rows that disagree. Write down what you decide, and why.
3. Create a new, empty table on a branch, with `IcebergResource.ensure_table`.
4. Copy the corrected rows into it. Load them in parts if there are many, because Phlo keeps each part in memory.
5. Compare the two tables row by row. You should be able to explain every difference. The same number of rows is not enough.
6. Check and adopt the new table: steps 2 to 4 of this guide.
7. Point the people and programs that read the old table to the new one. Keep the old one until you are sure.

## Related

- [Control how rows are written](../guides/control-how-rows-are-written.md)
- [The exact rules for history tables](python-api.md#immutable-history-mode)
- [Manage catalog branches](../guides/manage-catalog-branches-and-migrations.md)
