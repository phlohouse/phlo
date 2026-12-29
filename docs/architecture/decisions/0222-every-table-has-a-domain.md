# ADR 0222: Every table has a domain, and lists of tables are grouped by it

## Status

Accepted (2026-12-29).

- Decision owner: Phlo project maintainers
- Applies to `phlo.domains`, `phlo.descriptions`, `phlo assets list`, `phlo assets domain`, the phlo-api routes that list tables, runs and jobs, and every list of tables in Observatory.
- Replaces decision 2 of [ADR 0143](0143-tables-found-by-team-and-map.md). Builds on [ADR 0214](0214-an-owner-is-named-where-it-shows.md), which keeps an owner in `descriptions/`.

## Context

A lakehouse soon holds data about more than one subject. Sources listed the tables of an online shop and of a glucose monitor in one row of names, and nothing said which was which. Observatory had a "team", which was the table's owner, or else its group. That mixed two questions. Naming an owner moved a table away from the others it belongs with, and a model without an owner was counted under the layer it was built in, such as gold.

## Decision

1. **A domain is what a table is about, and an owner is who looks after it.** They are two fields, and one never stands in for the other. "Team" is gone from the API and from Observatory.
2. **phlo works the domain out.** What a person chose comes first, then a `domain` tag in code, then the asset's group or a model's folder, then the domain of the tables it is built from. Nothing has to be configured.
3. **A group that names a stage or a tool is no domain.** `gold`, `staging` and `dbt` say how a table is made. The list of such words is in `phlo.domains`.
4. **A table built from several domains has none until somebody says so.** It is listed under "No domain". Picking one of them would be a guess.
5. **A person can change it on the table's page or with `phlo assets domain`.** It is kept in `descriptions/<table>.yml`, and waits for a review where the project requires one.
6. **Lists of tables have a heading for each domain.** Headings fold. A list with one domain has none, and a list of more than 100 rows starts with only its first heading open. Where a list is not of tables, such as runs and jobs, the domain is a column and a filter.

## Consequences

- Sorting works inside each domain, so the most used tables overall no longer stand together.
- `team` is now `domain` in the answers and filters of phlo-api, without an alias.
- Moving a load to another group also moves the models built from it.
- A folder whose name is a stage that phlo does not know shows up as a domain, until somebody names the right one.

## Alternatives considered

- **A domain column in every list.** Rejected: it has to be read row by row, and takes width from narrow lists.
- **One switch at the top that limits every page to a domain.** Rejected: it answers nothing until it is used, and hides failures in the other domains.
- **A coloured mark for each domain.** Rejected: colours already say how a table is doing, and they run out after a few domains.
- **Require a domain on every asset.** Rejected: the group already says it for most.
