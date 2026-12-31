# ADR 0232: A data product is published in one step

## Status

Accepted (2026-12-31).

- Decision owner: phlo project maintainers
- Applies to publishing tables and data products from Observatory, the API, agents and the command line.

## Context

phlo keeps a state for each table: claimed, in review, promoted, published. To publish a data product of three tables, somebody had to type twelve commands in the right order, each with the state that it expected. Observatory showed what was missing and had no button. One person could take all of the steps, so the review said nothing, also in projects that require one for a change to a model.

## Decision

1. **One step publishes all of it.** `phlo products publish`, the Publish button and the request of an agent do the same. Each table still goes through its states, and each move keeps its own record.
2. **All tables or none.** phlo looks at every table first. When one lacks something, it says what, and moves none. If something changes halfway, doing it again takes up what is left.
3. **`changes.review: required` counts here too.** Whoever puts a table up for review cannot approve it. The first person who publishes asks for the review, and the second one approves and publishes. This is checked where a table is promoted, so the single steps follow it as well.
4. **Without sign-in there is no second person.** Everyone has the same name then, so nobody would ever be able to approve.
5. **An agent asks, and a person decides.** No setting lets an agent publish by itself, as with the other reviews.

## Consequences

- Publishing through the API needs `asset.manage`, the permission that puts a change to a model live.
- Data products made in Observatory are kept under the project's name in place of its folder, so that the command line finds them.

## Alternatives considered

- **Leave out the states and only keep "published".** Projects that review their tables by hand use them.
- **A setting of its own for this review.** A project that wants a second person for a change to a table would have to know that publishing is another door.
- **Publish the tables that are ready.** People would then use a data product of which a part has failed its checks.
