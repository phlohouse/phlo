# ADR 0218: A report has its own readers

## Status

Accepted (2026-12-28).

- Decision owner: Phlo project maintainers
- Applies to `phlo.reports`, the capability `report_renderer`, `phlo-reports`, `/api/v1/reports`, and the page Reports in Observatory.
- Uses exports ([ADR 0119](0119-deliver-exports-to-named-destinations.md)) and the rules about who sees which data ([ADR 0090](0090-access-policies-on-every-engine.md)).

## Context

A report keeps a copy of the rows that it shows. The rules about who may read a table do not reach that copy. One answer is to let people open a report only if they may read all its tables. But then a manager who only wants the result needs rights on tables that they never open. The other answer is to let the author choose the readers. Then the report must not let anyone see, or show, what the author may not see.

## Decision

1. **A report has its own list of readers.** It is separate from who may read the tables. The author manages the list, and administrators can change it too. At first, only the author and administrators can open the report.
2. **Someone on the list can only read,** unless the author lets them change the report. They can then change its text, but not who it is for, when it is built or where it goes.
3. **A report is built with the access of the person who saved it last.** Columns and rows that are hidden from that person stay hidden, and Phlo reads the rules again for each build. So that person can show what they see, and nothing else.
4. **The file never says whose access that is.** If it did, anybody who can change the project's files could read data as somebody else. Phlo keeps its own record of each save. If a file no longer matches that record, Phlo builds its report as a person with no name and no role. Observatory says so. Saving the report there fixes this.
5. **A report is a file in `reports/` and an asset.** The asset is an export, so a new build replaces the old one in one step and can be sent to the project's destinations. A report is built again when its tables load, or at its own set time.
6. **Phlo runs the SQL.** A package only draws the page, as a `report_renderer`. So the rules work the same way with every package that draws, and on every query engine.
7. **Observatory shows the page in a closed frame.** The page cannot reach Observatory or the API, or find out who is signed in.

## Consequences

- A reader does not see which tables a report uses, or what is wrong with it.
- An old build keeps what its author could see at the time. If somebody loses the right to read a table, earlier builds do not change. Deleting the report deletes them.
- If Git or a text editor changes a report, you must save it in Observatory before it shows protected data again.
- A PDF needs a browser. In a project with `phlo-reports`, the images include Chromium, which makes them larger.

## Alternatives considered

- **Open a report to those who may read all its tables.** Rejected by the maintainer: the author should choose.
- **Build a report with every rule switched off.** Rejected: anyone who can write a report could then read every hidden column.
- **Build it for each reader, with that reader's access.** Rejected: two people would see different numbers in the same report, and for a sent copy, Phlo has no reader whose access it could use.
- **Let QueryMD run the SQL.** Rejected: QueryMD opens DuckDB itself, so it would skip the rules and the other query engines.
