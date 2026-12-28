### Added
- phlo-stencil: a new package that loads Excel workbooks with a shared layout, such as forms, into typed tables. Add it with `phlo services add stencil`
- observatory: **Sources → Excel**. Choose a workbook, mark its values on the sheet, and get the tables. A workbook that does not fit shows its wrong cells in red
- phlo-files: a parser can fill typed tables of its own, which always match the files in the folder. `parsers={"*.xlsx": "stencil:lab_report"}` chooses how a parser reads
- phlo: `get_workbook_readers` lets a package read, draw and edit the layouts of workbooks
- phlo-api: `/api/v1/workbooks`

### Fixed
- phlo-files: the lock files that Excel makes while a workbook is open, such as `~$report.xlsx`, are left out
- phlo-dlt: two runs that load the same table at once no longer fail with a missing file. The second waits until the first is done
- phlo-api: the name of a table that you dropped can be used at once for a new table from a file. It was refused for up to ten minutes
