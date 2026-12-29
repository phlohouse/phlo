# ADR 0143: Tables are found by team, and the map shows one table at a time

## Status

Accepted (2026-12-23). Decision 2 is superseded by [ADR 0222](0222-every-table-has-a-domain.md) (2026-12-29).

- Decision owner: phlo project maintainers
- Applies to `phlo_api.api.v1_tables`, `phlo_api.lookup`, `phlo_api.engine_columns`, the `/api/v1/tables`, `/api/v1/tables/about`, `/api/v1/tables/map` and `/api/v1/table-lists` routes, `in_observatory` on an access policy surface, and Observatory's Tables, Map and table pages.

## Context

Observatory showed every table in one list, one page of rows at a time, and a table's page had ten tabs named after the parts of the software: snapshots, audits, usage evidence. That works for ten tables. In a lakehouse with hundreds, nobody finds a table by paging, and a drawing of everything at once is a grey block. People also ask the same few questions about a table: is it up to date, is it right, who looks after it, what is in it.

## Decision

1. **The API searches, not the browser.** A search covers names, descriptions and columns, and an answer is one page. The page works the same with 40 tables and with 4,000.
2. **A team is the table's `owner`, or else its group.** This is the rule that Home and Runs already use. Nothing new has to be configured.
3. **People can keep their own lists.** A list belongs to one person and one environment. It holds names only, so it gives nobody access to anything.
4. **Column names come from what is already known, then from the query engine.** They are kept in memory and read again when the tables change. While some are missing, the page says that it searched only names and descriptions.
5. **The map starts from one table.** It shows what that table is built from and what uses it, and folds the rest into groups that can be opened. A failure is followed to who notices it first.
6. **A table's page answers the questions first.** Details of the store and the engine come after. Each part is read on its own, so a query engine that is down costs the rows and not the page.
7. **What is hidden is shown as hidden.** An engine says whether Observatory itself reads through a restricted place (`in_observatory`). A masked value is then marked as hidden, so that nobody takes it for an empty one.
8. **History is the versions of the table together with the runs that failed.** Going back to a version is on the version.

## Consequences

- The API keeps the asset list for a few seconds, and while it reads a new one it answers with the list it has, for up to a minute. A change is always checked against a list that was just read.
- The first search after a start asks the engine for every column once.
- A table store without versions shows the runs of the last seven days instead.

## Alternatives considered

- **One drawing of every table, with zoom.** Rejected: with 400 tables nothing on it can be read.
- **A search index in a service of its own.** Rejected: names, descriptions and columns of thousands of tables fit in memory.
- **Lists shared by a team.** Rejected for now: a team is already a list.
