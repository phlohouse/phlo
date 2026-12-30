# phlo-stencil

Loads Excel workbooks that share a layout, such as forms and reports, into typed
tables. A [stencil](https://github.com/phlohouse/stencil) is a file that says which cells
and ranges hold which values.

Save each stencil as `stencils/<name>.stencil.yaml`:

```yaml
name: lab_report
description: One workbook for each batch.
discriminator: {cells: [B1]}     # the cell that says which version this is
versions:
  "v1":
    fields:
      batch_id: {cell: B2}
      signed_on: {cell: B3, type: date}
      results:
        range: A8:C              # from row 8 down, until the rows end
        type: table
        columns: {A: sample_id, B: analyte, C: {name: value, type: float}}
```

Then use it in a files source:

```python
import phlo


@phlo.ingest.files(
    name="lab",
    location="inbox/lab",
    include=["*.xlsx"],
    parsers={"*.xlsx": "stencil:lab_report"},
)
def lab():
    """Reports from the lab."""
```

This fills two tables. `lab_report` has one row for each workbook.
`lab_report_results` has one row for each result. Every row says which file it came
from. With `"stencil"` and no name, phlo tries every stencil in the project on each
workbook.

The tables always match the files in the folder. If a workbook does not fit its
stencil, phlo lists everything that is wrong with it. The tables stay as they were
until you correct the workbook or move it out.

This package brings the pages for workbooks in Observatory. Their source is in
`observatory_ui`. To mark the cells on a picture of the workbook, choose
**Sources**, **Add a source**, **Excel**.
