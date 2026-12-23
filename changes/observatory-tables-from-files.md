### Added

- Observatory: turn a CSV file, or a sample, into a table. phlo works out the columns and asks only what it cannot tell. Then add checks, ask a question about the data, and choose when new files are loaded.
- Observatory: when a row is wrong, see that row, then correct the file, load the others, or drop the check.
- Observatory: undo takes a table made from files back and keeps the files.
- Observatory: a page that takes long to load says so.
- phlo-dlt: `merge_strategy="replace"` puts the rows of a load in place of all rows in the table, in one commit.
- phlo-api: `/api/v1/file-tables`.
- phlo: table stores can offer to remove a table (`TableRemovalStore`), and orchestrators to read the project again (`DefinitionsReloader`).

### Changed

- phlo: `phlo services init` makes the folders `inbox` and `workflows/files`. For an older project, run `phlo services init --force` once.
- phlo: a new project's `.gitignore` leaves out `inbox/`, so that data files do not reach the repository.
- phlo: messages about a CSV file that cannot be read name the row and say what is wrong with it.
- Observatory: "Update now" offers only what the table can do, for example no older days for a table without days.

### Fixed

- phlo-ducklake: Observatory and other read-only queries can read tables whose rows are in files on disk. Only very small tables worked.
- Observatory: a page that is open shows new answers also when they take longer than the time between two reads.
- phlo-api: a list that was asked for just before a change no longer brings the state before it back.
- Observatory: the search box, incidents and data products find every table in a lakehouse with more than 1,000.
- phlo-api: one table with a schema that cannot be read no longer hides the other tables, and a search says so when the query engine left out a table's columns.
