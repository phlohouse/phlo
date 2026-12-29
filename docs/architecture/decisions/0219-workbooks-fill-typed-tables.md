# ADR 0219: Workbooks that share a layout fill typed tables

## Status

Accepted (2026-12-28).

- Decision owner: Phlo project maintainers
- Applies to `phlo-files`, `phlo-stencil`, the capability `workbook_reader`, `/api/v1/workbooks`, and the tab Excel under Sources in Observatory.
- Extends [ADR 0110](0110-files-as-a-first-class-source.md).

## Context

A files source writes two tables. One lists the files. The other holds their text and rows, as JSON. That fits documents. It does not fit an Excel form, where each value has a fixed place, a name and a type. People who loaded forms had to get the values out of the JSON with SQL. A form that was filled in wrongly gave missing rows and no error.

## Decision

1. **A file parser can fill typed tables of its own.** It lists them as `tables`, each with its columns and types, and returns the rows of each file. `phlo-files` makes an asset for each table and adds which file every row came from. This works for every parser, not only for Excel.
2. **Those tables always match what is in the folder.** Each load replaces the whole table. A corrected workbook changes its rows. A removed workbook loses its rows. An empty folder is an error and changes nothing, because it is more often a lost folder than a wish to delete everything.
3. **One file that does not fit stops the load.** The tables stay as they were until somebody corrects the file or takes it out. The error names every wrong cell, not only the first.
4. **The layout is a file in the project.** `phlo-stencil` reads `stencils/<name>.stencil.yaml`. When it changes, every workbook is read again.
5. **Observatory only knows a `workbook_reader`.** The package that provides it lists the layouts, reads and draws a workbook, and brings the editor for its own format. Observatory shows the editor in a frame of its own and checks each edit on the server.
6. **Observatory writes the same files that a person would:** the layout and a files source. So you can read, change and keep both in Git.

## Consequences

- Each load reads and writes the whole table. That suits forms, which are small. It does not suit millions of rows.
- One wrong workbook blocks the others in its folder. Observatory shows which one, and can move it out.
- If you rename a column in the layout, it becomes a new column. Phlo never drops the old one by itself.
- `phlo-stencil` brings stencil and Sheetmap, so a project has them only when it adds the package.

## Alternatives considered

- **Load the workbooks that fit and leave out the others.** Rejected: a total over the table would be wrong, and nothing would say so.
- **Add only the rows of new files.** Rejected: a corrected or removed workbook would leave its old rows behind.
- **A separate decorator, such as `phlo.ingest.excel`.** Rejected: each stage has one family of decorators, and a files source already handles files, credentials and changes.
- **Build the editor into Observatory.** Rejected: stencil already has an editor. A second one would have to follow every change to the format.
