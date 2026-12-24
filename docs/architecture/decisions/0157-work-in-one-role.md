# ADR 0157: Work in one role, and check SQL table by table

## Status

Accepted (2026-12-24). Amends [ADR 0154](0154-roles-start-with-rules.md).

- Decision owner: Phlo project maintainers
- Applies to `phlo.identity.bridge`, the sign-in and authorization of `phlo-api`, the Query page, notebooks and the pickers in Observatory.

## Context

A person can have several roles, and all of them counted at once. Nobody could see what one role allows, or work with less than everything they have. Snowflake has `USE ROLE` for this.

The Query page and SQL cells also asked one question: may this person query the environment? A rule for one schema was either not enough to open the page or, next to a rule for the environment, made no difference. A role for one schema was therefore no use there.

## Decision

1. **A request can name one role.** The header is `X-Phlo-Role`. The caller's roles are then that role and the ones it includes, for every check of the request. Without the header, all roles count, as before.
2. **Only a role you have.** That is a role you were given, or one that it includes. An administrator may choose any role, to see what it allows. Any other role is refused with `403`. It is never ignored.
3. **`USE ROLE` and the pickers do the same thing.** `USE ROLE sales` on the Query page moves all of Observatory to that role, as its picker does. In a notebook it moves only the notebook, whose role is saved in the file. `USE ROLE ALL` goes back to all roles.
4. **A schedule keeps its role.** The role is part of what the owner signs. At each run Phlo looks up again which roles the owner has, and pauses the schedule if that role is no longer one of them. `USE ROLE` in a cell works as it does when the owner runs the notebook: it is part of the code that they signed, and it takes only roles that they still have.
5. **SQL is checked table by table.** Phlo parses the SQL and asks the rules about every table and view that it names. A rule for the environment covers all of its tables, and a rule for `gold.*` covers those. The list of tables shows only what the caller may read or query.
6. **A rule for some tables opens the page.** Somebody whose only rule is about tables can open Observatory and the Query page. Each operation behind them then checks the tables.
7. **The record says which role was used.** Records of changes hold the person and the role that they worked in.

## Consequences

- In a project with rules for single tables only, more people can open the Query page than before, and they see those tables.
- A view is checked by its own name. Whoever may query a view sees what it selects, also from tables that they may not query. SQL databases do the same.
- The answers that a notebook has saved are shown to other people only if they may know every table, because the file does not say which tables an answer came from.
- With another authorization backend than the one in Phlo, a rule for some tables does not open the pages. Phlo cannot list the rules of such a backend.

## Alternatives considered

- **Keep the role on the server, per person.** Rejected: two browser tabs or an agent of the same person would change each other's role.
- **Let a chosen role apply to writes only, as Snowflake does with secondary roles.** Rejected: people would have to learn two rules for one word.
- **Leave table checks to the engine.** Rejected: DuckDB has no users, and the read-only Trino answers as one user.
