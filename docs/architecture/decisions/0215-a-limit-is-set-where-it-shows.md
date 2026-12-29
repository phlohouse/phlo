# ADR 0215: When a table is late is set where it shows

## Status

Accepted (2026-12-28).

- Decision owner: phlo project maintainers
- Applies to `descriptions/`, `phlo.descriptions`, `POST /api/v1/descriptions`, everything that asks whether a table is late, and Observatory's Metrics, Datasets, Runs and Incidents pages.
- Follows [ADR 0214](0214-an-owner-is-named-where-it-shows.md), which did the same for owners.

## Context

Observatory said that nothing tells when a table is late, that nobody had said what it is, or that metrics belong in a file, and left people to find the place. A limit could also come from three places that did not know about each other: the code, the settings, and an incident policy in the API's database, which only alerts used.

## Decision

1. **`descriptions/<table>.yml` may have `freshness_hours`,** a whole number of hours. Observatory writes it as a change, with the same review and undo as an owner.
2. **It wins over every other limit:** the code, an incident policy and the settings of a layer. The API says which one counts, in `late_after_from` and `freshness_from`.
3. **It is read when it is asked for.** So it counts without a build or a restart, for every orchestrator's alerts, and the limit in the code is back once this one is taken away.
4. **A note about something missing has the way to add it,** when phlo can keep that in a file of data or in its database: descriptions, metrics from a draft, owners of datasets and of a job's table, and what happened in an incident.
5. **What is Python stays in the code.** A change from a page never writes Python, because the lakehouse's computer would run it. That covers a job's own schedule, `on_schema_change` and, when changes need a review, the file of a check. Where an export goes, the sign-in service and the terminal stay at the lakehouse's computer too, because they decide who gets data or a shell.

## Consequences

- One number decides whether a table is late, on the page and in an alert.
- Dagster's own pages show the limit from the code, and not this one.
- Observatory cannot take off a limit that is in the code. It can set another one.

## Alternatives considered

- **Use the incident policy.** Rejected: it is in a database, for one environment, and not in Git or reviewed.
- **Let the shortest limit win.** Rejected: nobody could then give a table more time than its code does.
