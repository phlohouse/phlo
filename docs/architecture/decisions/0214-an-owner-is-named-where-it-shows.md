# ADR 0214: A table's owner is named where it shows

## Status

Accepted (2026-12-28).

- Decision owner: phlo project maintainers
- Applies to `descriptions/`, `phlo.descriptions`, `POST /api/v1/descriptions`, the owner in Observatory, `phlo governance` and phlo-catalog-plugin.
- Amends [ADR 0190](0190-people-can-ask-a-model-of-their-choice.md), which made `descriptions/`.

## Context

Observatory said that a table had no owner, and told people to add one where the table is defined. Whoever knows the owner often does not write the code. The place also differs: an argument of a decorator, a comment in a SQL model, or `meta` in dbt's YAML.

## Decision

1. **`descriptions/<table>.yml` may have an `owner`.** It works for every table, however it is made. Observatory writes it as a change, with the same review and undo as a description.
2. **It wins over the owner in the code,** as a description does. Without one in the file, the owner in the code counts.
3. **It is there for dbt models too.** Their descriptions stay in dbt's YAML. An owner in dbt's `meta` is part of the model, so a change of it would build the model again.
4. **Everything in phlo that asks who owns a table reads it:** Observatory, `phlo governance`, datasets and the facts that go to phlo-catalog.

## Consequences

- An owner can be named without a new build or a restart.
- The code and the file can name different owners. phlo then shows the one in the file, and dbt's own documentation the one in `meta`.
- Observatory cannot take off an owner that is in the code. It can name another one.

## Alternatives considered

- **Edit the code.** Rejected: a change from a page never writes Python, because the lakehouse's computer would run it.
- **Keep owners in the API's database.** Rejected: they would not be in Git, not be reviewed, and be gone after a move.
