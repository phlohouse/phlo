### Added

- phlo-api: `POST /api/v1/workbooks/{name}/leave-out` loads without the workbooks that do not fit. They wait in `inbox/left-out` until a corrected one is added, or the layout is changed so that they fit.
- phlo-observatory: when some Excel workbooks do not fit, their page offers to load the ones that do, and keeps showing which are not in the tables.

### Fixed

- phlo-stencil: the picture of a workbook marks only the cells that are wrong, not the whole table around them.
- phlo-stencil: dates are shown year first everywhere, such as 2026-12-01.
- phlo-observatory: the page of a form with a workbook that does not fit says so in plain words, not with the error of the last load.
