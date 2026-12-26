# ADR 0199: A lake's catalogue can live in MotherDuck

## Status

Accepted (2026-12-26)

- Decision owner: Phlo project maintainers
- Applies to `phlo storage use motherduck`, `MovableCatalogueStore`, `EngineAttachment.settings`, phlo-ducklake and Observatory's Storage page.

## Context

A puddle's tables can be in a bucket ([ADR 0198](0198-table-files-move-while-the-project-runs.md)), but its catalogue is a file on one computer. To share the tables, somebody had to run a PostgreSQL that every computer reaches. MotherDuck keeps DuckLake catalogues as a service, and people who like DuckDB often have an account.

## Decision

1. **Only the catalogue moves.** DuckDB on the project's own computer still loads and answers. The files stay in the person's bucket, which is why the catalogue can move only once they are there.
2. **The catalogue is one of MotherDuck's own DuckLake databases**, made with `TYPE DUCKLAKE` and the bucket's address. phlo attaches the catalogue behind it. MotherDuck can then show and read the same tables. An ordinary MotherDuck database cannot hold a DuckLake catalogue next to the account's other databases.
3. **The rows of the catalogue are copied as they are**, so the tables keep their versions. Small writes that DuckLake still held in the catalogue are written to files first, because each kind of catalogue stores them in types of its own. DuckLake cannot do that for a dropped table, so those rows are converted.
4. **Writers stop for the whole copy**, since a catalogue is small and changes with each write. Every table is read through the copy before the settings change.
5. **MotherDuck gets the bucket's keys unless the person says no.** Without them it lists the tables and cannot read them. The person sees this before they agree. Moving back removes the keys again.
6. **A table store says whether a service can keep its catalogue**, with `MovableCatalogueStore`. The command and the page know no store by name.
7. **An attachment can carry settings that DuckDB takes only once**, before the first attach, such as the token. A DuckDB process that is already open with another token is not used again. dbt gets them through a small plugin, and the generated profile names the token's variable and never holds the token.

## Consequences

- Each step of a load or query asks MotherDuck and waits for the answer. With small tables a query took 5 to 8 seconds longer, and a run of 12 tables took 90 to 150 seconds instead of 20. Attaching the lake is about a seventh of that, so keeping it attached between steps would help little. Without the internet nothing works.
- MotherDuck has no tokens for one database. A token opens the whole account, and `phlo connect` warns about it.
- Two writes that delete rows from the same file at once conflict, and one is tried again, as with PostgreSQL.
- A backup does not hold the catalogue, and says so.
- The check with a real account runs only when a person starts it.

## Alternatives considered

- **Let MotherDuck answer the queries too.** It would need its own SQL dialect limits, access rules and prices in phlo. Nothing here stands in its way later.
- **Let MotherDuck keep the files as well.** The project could then not leave without copying every file out.
- **Load every table again into a new catalogue.** It is simpler, and loses the history of the tables.
