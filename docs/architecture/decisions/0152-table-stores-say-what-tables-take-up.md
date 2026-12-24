# ADR 0152: Table stores say what tables take up

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Applies to the `TableSizeStore` capability, `phlo storage`, and Observatory's Storage page.

## Context

A lakehouse fills its disk without anyone noticing. Every load leaves the version before it, and frequent small loads leave a table in thousands of small files. Loads fail when nothing is left.

Phlo could already compact an Iceberg table and delete files nothing uses. That takes a plan, a token and limits for each table and each step, and works for one table format. Nobody could see which tables need it, or how much space they would get back.

## Decision

1. **A table store says what its tables take up.** `TableSizeStore.lake_size` returns, for each table, the data as it is now and what only earlier versions use. The store works it out in the way that suits its format, for all tables at once. No page or command knows a format by name.
2. **What is not known is said, not shown as zero.** If the bucket cannot be listed, the old versions have no number and the page says why.
3. **Tidying is one action.** It joins small files, then deletes versions older than a number of days that the person sees and can change. Seven days is the default.
4. **Tidying uses the same guards as before.** An Iceberg file is deleted only when no branch, tag or recent version uses it. The planned maintenance commands stay, for people who want to read the list of files first.
5. **It runs where the project's work runs.** The host helper of [ADR 0146](0146-a-helper-on-the-host.md) starts it, and never while a backup is being made.
6. **The rest of the disk is shown, and left alone.** Container images and build caches are shared with other projects, so the page gives the command and does not run it.

## Consequences

- Only administrators see the page and can tidy.
- Joining the files of an Iceberg table makes it larger until the old files are past the days to keep. The page says so.
- DuckLake keeps one history for all tables, so deleting the old versions of one deletes those of all. The page says so before anyone confirms.
- A table store that does not implement the capability still works. The page then shows only the disk.
- Podman cannot say how large single volumes are, so the page leaves them out there and says so.

## Alternatives considered

- **Tidy every table on a schedule by default.** Rejected: it deletes history, and how long to keep that is the team's choice.
- **Measure the disk only.** Rejected: it does not say which table to look at.
- **A separate list of files for each table on the page.** Rejected: it helps nobody decide, and the planned commands have it.
