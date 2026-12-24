# ADR 0165: Applications read finished tables from Postgres, through generated APIs

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October and November 2025
- Evidence: [#13](https://github.com/phlohouse/phlo/pull/13) (2025-10-21, `spec.md`); [#28](https://github.com/phlohouse/phlo/pull/28) (2025-11-22, plan for moving from FastAPI to PostgREST); [ADR 0031](0031-observatory-as-core-and-dx-improvements.md) (removal of `phlo-fastapi`)
- Decision owner: Phlo project maintainers

## Context

Trino answers large questions in about a second. A dashboard with many readers, or an application that needs one row, asks many small questions and expects an answer in milliseconds. The plan of October 2025 therefore copied finished tables to Postgres.

The first API over those tables was written by hand with FastAPI. By November it had about 2,000 lines and more than 15 endpoints, and every new table needed more of them.

## Decision

1. **Finished tables are copied to Postgres** when an application needs them. The lake stays the original.
2. **The API is generated from the database.** PostgREST gives REST, and Hasura gives GraphQL for those who want it. Phlo writes no endpoint for each table.
3. **Both are optional services.** A project without applications needs neither.
4. **Someone who has not signed in reads only what was published.** The other schemas stay closed.

## Consequences

- A new published table is available over the API without code.
- The copy is as old as the last publish.
- Rules about who may read a row belong in Postgres and not in Python.
- `phlo-api` has another job. It serves Phlo itself and not the data of applications ([ADR 0174](0174-one-versioned-api-for-every-client.md)).

## Alternatives considered

The plan in #28 records these:

- **Tidy up the FastAPI code.** Rejected: it takes much maintenance, which was the problem to solve.
- **Hasura alone.** Kept beside PostgREST, for GraphQL.
- **Supabase.** Rejected as too much for this job.
- **Prisma.** Rejected because it is not made for REST.

## Related

- [Ways to serve data](../../concepts/ways-to-serve-data.md) and [Expose data](../../guides/expose-data.md)
- [ADR 0118](0118-connect-tools-outside-the-stack.md) and [ADR 0119](0119-deliver-exports-to-named-destinations.md)
