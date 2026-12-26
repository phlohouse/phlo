# ADR 0196: One table comes out of a backup that is open beside the project

## Status

Accepted (2026-12-26)

- Decision owner: Phlo project maintainers
- Applies to `phlo restore --table`, `phlo backup tables` and the Backups page.

## Context

A backup could only be put back whole. Somebody who lost one table had to give up everything that happened since in all others. The table is in the backup, but not as a file with its name: it is spread over a database dump that holds the catalogue and an archive of the object store, in a layout that each table store has for itself.

## Decision

1. **The backup is opened beside the project.** Its databases and volumes go into new ones, under a Compose project of its own without published ports, or into a folder with processes on free ports, and containers for the tools that only run in one. The table store then reads the table as it reads any other. It is removed afterwards, also after a failure.
2. **The table moves through `TableTransferStore`** ([ADR 0181](0181-table-stores-hand-over-tables.md)): exported from the copy, imported in the project, and compared column by column. Nothing in this knows a store by name. Delta and ClickHouse got the contract too.
3. **Services say that they hold tables** with the label `phlo.backup.tables`. Only those start, so a copy needs no web pages and no query engine.
4. **The project keeps running.** The import is one change to one table, like a load.
5. **The copy cannot reach what is in use.** It gets no name or option of a volume or network of the project, and phlo refuses to start it when one of its volumes is not its own. The project lends files that the backup does not have, such as models, to read only.
6. **A backup lists its tables**, so that a person can choose one without opening it. When they cannot be read, the backup is made without the list.
7. **A store says when its tables are elsewhere** with `OutsideTableStore`. Opening a backup would then show the tables of now, and phlo would report a restore that changed nothing.

## Consequences

- The whole backup is unpacked for one table, which takes its time and its space.
- Loads from after the backup still count as done. phlo says so, and does not decide which to run again.
- The copy runs on the images of now, so a backup from an old version opens as a whole restore of it would.

## Alternatives considered

- **Read the files in the archive directly.** It needs no copy, but a reader for each store and catalogue that keeps up with their formats.
- **Export every table to Parquet with each backup.** It makes restoring one table easy, and every backup about twice as large and slow.
- **Restore everything elsewhere and let the person copy the table.** That is what this does, without the person.
