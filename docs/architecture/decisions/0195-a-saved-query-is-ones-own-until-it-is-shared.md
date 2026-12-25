# ADR 0195: A saved query is one's own until it is shared

## Status

Accepted (2026-12-25)

- Decision owner: Phlo project maintainers
- Applies to the saved queries of the Query page and `/api/v1/queries/saved`.

## Context

Every saved query was for everyone, and whoever had the right to write could change or delete it. People save two kinds of things: a scratch query to come back to, and a query that a team relies on. In one list the first kind is noise for others, and a colleague can overwrite it. Somebody who may run queries but not write could save nothing.

## Decision

1. **There are two kinds.** A query has the scope `user` or `workspace`, and the name of who saved it first.
2. **A new query is one's own.** Sharing is a step that somebody takes, because taking back what others already saw is harder.
3. **Nobody else sees a `user` query**, administrators included. The API answers as if it did not exist. The audit log has a digest of its SQL and not the text, as for every query.
4. **Saving one's own takes the right to run queries** (`dataset.query`). Saving, changing or deleting one of the workspace takes `object.write`, as before. A token that names its scopes needs `project:write` for either, so that one for reading changes nothing that its owner saved.
5. **Sharing moves the query**, and does not copy it, so there is one text to keep right. Only its owner can take it back. Others can save a copy of their own.
6. **Without sign-in there is one list.** Everyone is the same user there, so a query cannot be kept from anybody, and phlo does not pretend that it is.
7. **Names and the limit of 100 count per list**: each person's own, and the workspace's. A name that is taken in somebody else's list is not given away.

## Consequences

- Queries from before stay with everyone and name no owner, so nobody can take them back.
- A lakehouse that turns sign-in on keeps its queries as those of the workspace.
- The queries of someone who leaves stay in the store, where nobody sees them.
- Whoever can read the database of Observatory's settings can read the SQL of all saved queries.

## Alternatives considered

- **Only the author may change a shared query.** It protects a query from colleagues, but a team can then not fix one whose author is away.
- **Sharing with chosen people or roles.** It needs a list of people for each query. The two kinds cover the need so far.
