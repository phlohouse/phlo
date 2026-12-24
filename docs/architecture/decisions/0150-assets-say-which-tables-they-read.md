# ADR 0150: Assets say which tables they read, and Phlo finds who writes them

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Applies to `AssetSpec.reads`, the capability registry, and every package that loads tables or builds models.

## Context

A model reads a table, and an asset writes it. To run them in order, Phlo needs the link between the two. People had to write it down: a `[phlo_transform.sources]` map for Phlo Transform, a `phlo_asset_key` line for each dbt source. Without it, `phlo materialize --select "*"` could build a model before its load had run.

Phlo already had both halves. A model names the tables it reads in its SQL, and a load declares the table it writes in its metadata. phlo-dbt guessed instead: it took a source called `raw_...` to be a dlt load.

## Decision

1. **The writer declares its tables.** `phlo/relation` names one, `output_tables` several, always with the schema. phlo-sling did not do so and now does.
2. **The reader declares its tables.** `AssetSpec.reads` maps each table to the key to use when nothing writes it.
3. **The registry joins them when assets are listed.** Only then has every package registered its assets, so their order does not matter. Orchestrators see plain dependencies and need no change. Lineage that a run reports asks the same function.
4. **A reader depends on every writer of its table.** If two loads write one table, it is complete once both have run. Nothing is picked.
5. **Schema and table must both match.** The catalog in front is ignored, as it is for checks.
6. **What a project names itself wins.** The two old settings stay for a table that no Phlo asset declares, such as one written by an asset defined straight in the orchestrator.

## Consequences

- A package from someone else gets the links by declaring its tables. No package is named in the code.
- A table that nothing declares behaves as before: a dbt source stays an external asset, with a warning, and a Phlo Transform source adds no dependency.
- A Fivetran connection without `tables=` declares nothing, so its dbt sources still need `phlo_asset_key`.

## Alternatives considered

- **Let phlo-transform read the assets of the ingestion packages.** Rejected: it depends on the order in which packages load, and phlo-dbt would need the same code.
- **Refuse a table with two writers.** Rejected: loading two regions into one table is normal, and the right order is known.
