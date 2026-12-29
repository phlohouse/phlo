# ADR 0223: One folder for each domain, and one word for each thing

## Status

Accepted (2026-12-29).

- Decision owner: Phlo project maintainers
- Applies to the layout of a project (`phlo.project_layout`), `phlo init`, `phlo pipeline`, `phlo run`, `phlo products`, `phlo migrate domains`, the API, Observatory, Phlo Transform and every page of the docs.
- Replaces the rules about "workflow", "pipeline" and "Dataset" in [ADR 0052](0052-domain-vocabulary.md), and the places in [ADR 0039](0039-dbt-project-under-workflows.md). Widens [ADR 0222](0222-every-table-has-a-domain.md) from tables to everything about a topic.

## Context

A project kept its code by step: `workflows/ingestion/`, `workflows/schemas/`, `transforms/`, `semantic/`, `reports/`. To see all there was about one topic, a person had to look in five places.

The words did not help. "Workflow" was the name of a folder, of one Python file in it, of the states a table goes through and of a branch. "Pipeline" was a job in Observatory and forbidden elsewhere. "Dataset" with a capital D was a table offered to others, "dataset" in a permission was any table, and a "data product" was a group of them.

We compared what the tools and books of this field use. A domain is a business topic and everything in it, in data mesh and in the catalogues of Databricks, Microsoft Fabric and DataHub. A pipeline is the code that loads and transforms, in Databricks, Fabric and Bruin. "Workflow" has no settled meaning. Airflow renamed its Dataset to Asset.

## Decision

1. **A domain is everything about one topic, and has one folder.** `domains/<name>/` holds `ingest/`, `transform/`, `checks/`, `metrics/`, `reports/`, `exports/` and `schemas.py`. A project makes only the parts it needs. What belongs to no single domain is in `domains/shared/`. dbt keeps its own project in `dbt/`.
2. **The folder gives the domain.** An asset, metric or report in `domains/shop/` is in the domain Shop, unless a person or the code says otherwise.
3. **Each word has one meaning.** They are in the [domain vocabulary](../../contributing/domain-vocabulary.md).

   | Word | Means |
   | --- | --- |
   | domain | everything about one topic |
   | pipeline | the code in a domain that loads and transforms |
   | asset | something Phlo can build; "table" when it is one |
   | job | the assets that a schedule or a person starts together |
   | run | one execution |
   | data product | what is offered to others: a table with an owner and a promise, or several under one name |

4. **"Workflow" and "Dataset" are gone**, and so is `materialize` as a command. `phlo materialize` is `phlo run`, `phlo workflow` is `phlo pipeline`, `phlo dataset` is `phlo products`. The permission `dataset.query` is `table.query`. Observatory has one page of data products, and its jobs are at `/jobs`.
5. **Another tool's own word stays.** BigQuery has datasets, GitHub has workflows and Dagster has materializations.
6. **One command moves an older project.** `phlo migrate domains` shows what it would change, and changes it with `--write`. It renames no table. Phlo stops with that advice when it finds code in `workflows/`, because otherwise the project would only seem to be empty.
7. **A check keeps the old words out.** `scripts/check_vocabulary.py` runs with the other source checks.

## Consequences

- Old names have no alias. A project has to be moved once.
- A model in `domains/shop/transform/gold/` is saved in the schema `gold`, so several domains share one. The folder no longer says the domain in the name of the table.
- The files of one step, such as all loads, are no longer in one place. `phlo assets list` shows them.

## Alternatives considered

- **Keep `workflows/` and call the folder in it a workflow.** It is the word people were most confused by, and it means something else in GitHub, Airflow and Temporal.
- **Call the folder a data product.** Most tables in it are not offered to anyone.
- **Folders by step, and the domain only as a field.** It was so for tables, and the files stayed apart.
