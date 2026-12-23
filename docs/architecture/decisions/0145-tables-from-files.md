# ADR 0145: A table can be a folder of CSV files and one description

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to `phlo.operations.csv_table`, `phlo_dlt.csv_table`, `merge_strategy="replace"`, the `TableRemovalStore` and `DefinitionsReloader` capabilities, `phlo_api.api.v1_file_tables` and the `/api/v1/file-tables` routes, the `row` kind of failure reason, and Observatory's pages under `/file-tables`.

## Context

Someone new to a lakehouse usually has a file, not an API. Until now the shortest way from that file to a table was a form with a destination, a branch and a review, and the result was a table that nobody could refresh. The data people already have also contains mistakes. One order without a country stopped the load, and the page showed a stack trace.

## Decision

1. **A file table is a folder and a description.** The CSV files are in `inbox/<table>` and the description is `workflows/files/<table>.yml`: columns, types, checks, schedule and owner. Both are in the project, so an engineer can read them, change them and keep the description in version control. Observatory writes nothing that a person could not have written.
2. **A load reads every file and replaces the table in one commit.** A corrected file corrects the table, and a removed file removes its rows. There is no state to keep. `merge_strategy="replace"` offers the same to every dlt asset, and a table store that cannot do it refuses.
3. **phlo asks only what it cannot work out.** Types come from the values. A date such as `03/12/2026` and a column with nothing in it are questions. A number that would lose digits stays text.
4. **One wrong row stops the load, and the page shows that row.** Nothing is saved, so the table keeps its last good rows. The failure has its own kind, `row`, and names the file and the line. A person can correct the file, load the rest, or drop the check.
5. **A row that is left out is written down.** The description names its file, its line and a digest of its content. When the file is corrected, the digest no longer matches and the row is read again.
6. **Undo takes back everything the path made.** The table is dropped through `TableRemovalStore`, which the table store implements. The description goes, and the files are moved to `inbox/taken-back`, not deleted.
7. **The orchestrator is asked to read the project again** through `DefinitionsReloader`, so that a new table can load at once. An orchestrator that always reads the project does not need it.
8. **Only people who may change the project see values from the files.** Access policies protect tables, and a file is read before any policy applies. Everyone else sees which row is wrong and why, without its values.

## Consequences

- A load costs as much as all the files together. Files are limited to 10 MB each. Larger or changing data belongs in an ingestion asset.
- `phlo services init` makes `inbox` and `workflows/files`, and the API container may write to them. An older project needs `phlo services init --force` once.
- `inbox/` is in the `.gitignore` of a new project, so that data does not reach a repository by accident. The descriptions are not ignored.
- A failed scheduled load is shown on Home and Runs like any other, and `alerts` in `phlo.yaml` sends it to people.

## Alternatives considered

- **Extend the upload form that already existed.** Rejected: it makes one candidate table on a branch, for review. It has no schedule and no next file. It stays for that purpose.
- **Load only new files.** Rejected: a corrected file would then need special handling, and what is in the table would depend on the order of past loads.
- **Load the good rows and report the bad ones later.** Rejected as the default: a total that is quietly too low is worse than one that is a day old. It is one button away.
- **Keep the description in the API's database.** Rejected: the project would no longer say what the lakehouse contains.
