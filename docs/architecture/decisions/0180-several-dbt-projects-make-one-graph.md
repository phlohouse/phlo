# ADR 0180: Several dbt projects can form one graph of assets

## Status

Accepted (back-filled 2026-12-24).

- Original decision: August 2026
- Evidence: [#794](https://github.com/phlohouse/phlo/pull/794) and [#796](https://github.com/phlohouse/phlo/pull/796) (2026-08-27)
- Decision owner: Phlo project maintainers

## Context

Phlo found every dbt project in a folder but used only one, the first in the alphabet, and said nothing about the others. Teams that keep a dbt project each could not see how their models depend on one another.

## Decision

1. **`DBT_PROJECT_DIRS` lists the dbt projects to use together.** Without it, one project works as before.
2. **Names can carry the project**, as in `sales.deal_pipeline`, with `DBT_NAMESPACED_ASSET_KEYS`.
3. **Each project writes to its own schema**, unless `DBT_SHARED_SCHEMA` says otherwise.
4. **A clash is an error.** Two projects with the same name, or two assets with the same key, stop the start.
5. **A model may name an asset of another package**, such as a load. Phlo checks such names when all packages have reported their assets, and warns once for each that does not exist.

## Consequences

- One run can follow data from one team to another.
- The projects share one installation of dbt and its adapters.
- Turning on the names with the project changes the keys of existing assets.

## Alternatives considered

- **Let each package check its own references.** The first version in #794. It warned about every load, because dbt does not know them.

## Related

- [ADR 0039](0039-dbt-project-under-workflows.md), [ADR 0151](0151-assets-say-which-tables-they-read.md) and the [Federated Domains example](https://github.com/phlohouse/phlo/tree/main/examples/lakehouses/federated-domains)
