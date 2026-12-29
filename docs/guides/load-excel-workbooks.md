# Load Excel workbooks

Some workbooks are forms. A new file arrives every week, always with the same cells filled in. Phlo can read those cells into typed tables. You mark once where the values are, and Phlo reads every later workbook the same way.

Use this when the values are always in the same places, such as a name in B2 and a table that starts on row 6. If your file is one plain table with a header row, [turn the file into a table](set-up-observatory-locally.md#turn-a-file-into-a-table) instead. To search the text of all kinds of files, [load files](load-files.md).

## 1. Add it to your project

In a project that already runs [Observatory](set-up-observatory-locally.md):

```bash
uv run phlo services add stencil
```

## 2. Mark the values

1. Open **Sources → Excel** and choose **Choose a workbook**. Pick one that is filled in. If Phlo does not know this form yet, the workbook opens with a name on each value and table that Phlo recognises.
2. The line above the sheet says how many of them Phlo isn't sure about. Choose **Check them** to go through those.
3. Click a name to change it, or to choose how the value is read. Click a heading to change the name of that column or to leave it out. If something has no name yet, click the cell, or drag over the table, and choose **Read it**.
4. Look at the tables on the right. They show each column with the value from this workbook. Then name the form and choose the button that makes the tables, such as **Make 2 tables**.

Phlo recognises the form next time by its title. If the form has no title, Phlo uses the first label. To choose another cell, open **Advanced** and choose **Pick another cell** under **How this form is recognised**. Without such a cell, Phlo treats every workbook as this form.

Phlo loads the workbook. A form called `site_visit` gives you:

| Table | One row per |
| --- | --- |
| `raw.site_visit` | workbook, with a column for each cell that you marked |
| `raw.site_visit_measurements` | row of the table `measurements` in each workbook |

The columns `file_path` and `file_id` say which file each row came from. Use `file_id` to join the tables.

## 3. Add more workbooks

Put them in the folder `inbox/site_visit`, or choose **Add a workbook** on the form's page. Phlo looks in the folder every minute.

The tables always match the folder. If you correct a workbook, its rows change. If you remove a workbook, Phlo removes its rows. If you remove the last one, the tables stay as they were and the load says so, in case the folder went missing.

## When a workbook does not fit

A cell can be empty, or hold a word where a number should be. Phlo then loads nothing, and the tables stay as they were. Open the form's page. The workbook is at the top of the list, and the picture of its sheet shows the wrong cells in red.

- Correct it in Excel and add it again under the same name.
- Or choose **Load the 2 that fit**. The number on the button is how many workbooks in your folder fit. Phlo loads them and moves the others to `inbox/left-out`. The page lists those others under **Not in the tables**. To load one later, add a corrected copy, or change the layout so that it fits. If a new workbook does not fit, Phlo stops loading again until you choose.
- Or choose **Leave it out for good**. Phlo moves the file to `inbox/taken-back` and removes it from the page.

If a cell may be empty, choose **Change the layout**. Then open **Advanced**, pick the value under **Rules** and set **Filled in** to **No**.

## Change what is read

Choose **Change the layout** on the form's page. After you save, Phlo reads every workbook again.

- A new or renamed value gets a new column. The old column stays, and is empty from then on.
- If you change the type of a column, the load fails, because Phlo does not change the type of an existing column. Drop the table and load again. To drop it, run `DROP TABLE raw.site_visit` on **Query**.
- If you rename a table or take it out, the old one stays as it was. Drop it the same way when you no longer need it, or before you use its name again.

A new edition of the form may put values in other places. If it does, open **Advanced** and choose **Add a kind**. Then give Phlo a workbook of the new edition. Each name moves to where its label is now. The line above the sheet counts the names to check. To tell which kind a workbook is, Phlo reads the cell that it recognises the form by. Both editions fill the same tables. After you save, choose **Add a workbook** to load the new one.

**Take the tables back**, in the **...** menu, removes the tables and stops the loads. Phlo keeps the workbooks and the layout in `inbox/taken-back`.

## Write it in files

Observatory writes two files. You can also write them yourself. `domains/site_visit/ingest/site_visit.stencil.yaml` is the layout, called a [stencil](https://github.com/phlohouse/stencil):

```yaml
name: site_visit
description: One workbook for each visit.
discriminator: {cells: [A1]}
versions:
  Site visit form:
    fields:
      visitor: {cell: B2}
      seen_on: {cell: B3, type: date}
      site: {cell: B4}
      measurements:
        range: A6:C
        type: table
        columns: {A: what, B: {name: value, type: float}, C: unit}
    validation:
      site: {required: false}
```

`domains/workbooks/ingest/site_visit.py` loads the folder with it:

```python
import phlo


@phlo.ingest.files(
    name="site_visit_workbooks",
    location="inbox/site_visit",
    include=["*.xlsx", "*.xlsm"],
    parsers={"*.xlsx": "stencil:site_visit", "*.xlsm": "stencil:site_visit"},
)
def site_visit_workbooks():
    """Workbooks that fill site_visit."""
```

This is a [files source](load-files.md). So the workbooks can also be in a bucket, on an SFTP server or in a mailbox. With `"stencil"` and no name, Phlo tries every layout in the project on each workbook.

A type is `str`, `int`, `float`, `bool`, `date` or `datetime`. Without one, a value is text.

## Good to know

- Save the workbook in Excel first. Phlo does not calculate formulas. It reads the results that Excel saved.
- Phlo cannot read the old `.xls` format, or a workbook with a password.
- The table names come from the layout. So two layouts cannot fill tables with the same name.

[ADR 0219](../architecture/decisions/0219-workbooks-fill-typed-tables.md) explains why it works this way.
