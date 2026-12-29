### Added

- phlo-observatory: when you open a new Excel form, phlo marks the values and tables that it recognises. Each name appears on the sheet beside its value. The line above the sheet takes you to the names that you should check. Click a name to change it, or click a heading to rename the column or leave it out.
- phlo-observatory: beside the sheet, each column shows how it is read and its first value. Click a column to find it on the sheet.
- phlo-stencil: when you add a new edition of a form, each name moves to where its label is now.

### Changed

- phlo-stencil: now uses stencilpy 0.13. Its layouts can leave a column out (`C: null`). They can also say whether a table has headings (`header: true`).

### Fixed

- phlo-api: a workbook that was left out no longer comes back after a corrected one was copied into the folder by hand and then set aside.
