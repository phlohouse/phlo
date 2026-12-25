# ADR 0193: Bring back a dropped table

## Status

Accepted (2026-12-25)

- Decision owner: Phlo project maintainers
- Applies to `phlo.storage.dropped`, `UNDROP TABLE`, `/api/v1/dropped-tables`, `phlo storage dropped` and `undrop`, and the table stores.

## Context

People can change tables with SQL, and each change to the rows has a way back. A `DROP TABLE` had none, although the data is usually still there: Nessie keeps the commit before the drop, DuckLake keeps the snapshot, and ClickHouse waits some minutes before it deletes. Without a command, getting it back takes knowledge of each of them, at a bad moment to learn it.

## Decision

1. **The table store finds and restores dropped tables.** `DroppedTableStore` is an optional capability. Core, the API and Observatory name no store.
2. **An Iceberg store asks its catalogue.** The files stay after a drop, and only the catalogue knows which metadata file the name had. That is the capability `CatalogDroppedTables`, and Nessie has it.
3. **Phlo keeps no list of its own.** The stores' history also knows about drops from Trino, dbt or a script. A list by Phlo would miss those, and could name tables that are gone.
4. **A table comes back whole or not at all.** The Iceberg store checks that every file is there before it changes the catalogue.
5. **A name that is taken is refused.** The table that is there now is never replaced. The person gives another name.
6. **`UNDROP TABLE` needs the right to change the table**, and is refused for a table with rows or columns hidden from the person. A table that needs approval may come back under its own name, because its rows were approved before. No other table may take its name.
7. **Working tables stay out of the list.** dbt and other tools make and drop tables on every run. The transformation provider says which names those are.
8. **It adds no waiting time.** How long a dropped table is kept is what the store keeps anyway.

## Consequences

- On DuckLake, all tables share one history. Tidying one table ends the way back for every table dropped before the days that are kept. The guide, the terminal and Observatory say so.
- DuckLake cannot put a dropped table back in its catalogue, so its rows are copied into a new table. A large one takes as long as a copy, and its older versions do not come back.
- In ClickHouse there are about eight minutes, unless the server is set to wait longer.
- A dropped view or schema is not brought back. A table whose schema is gone comes back with the schema.

## Alternatives considered

- **Rename a table on `DROP`, and delete it later.** Rejected: it works only for drops that go through Phlo, and leaves names that other tools list.
- **Go back to an earlier commit of the whole catalogue.** Rejected: it would undo every other change since then.
- **Support Delta too.** Nothing in Phlo remembers the name of a dropped Delta table. Left out until a catalogue does.
