# ADR 0161: Work is described as assets, and Dagster runs them by default

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2025
- Evidence: [`44f8014c`](https://github.com/phlohouse/phlo/commit/44f8014cded475584b2c9948fe15935ac33f1aad) (2025-10-08, jobs replaced by assets), with `ASSET_BASED_ARCHITECTURE.md` in that commit
- Decision owner: Phlo project maintainers

## Context

Dagster was there from the first days of the repository. **No issue or document records why it was chosen over Airflow, Prefect or another orchestrator.**

The first version had three separate jobs for loading, transforming and checking. The document that came with the change says that they had no clear order between them, showed nothing of the lineage and had to be coordinated by hand.

## Decision

1. **The unit of work is an asset**, usually one table, and not a job. An asset names the assets that it needs.
2. **Order, lineage and backfills follow from the assets.** Nobody writes a separate graph.
3. **Dagster is the default orchestrator** of the lake.

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

- **Phlo is about tables, and so are Dagster's assets.** In Dagster the asset comes first, and the run follows from it. Airflow and Prefect start from tasks. With those, Phlo would have had to keep its own list of which table comes from which.
- **What a lakehouse needs was already there in October 2025**: days as partitions, backfills, checks that belong to a table, and a graph of all tables. Airflow got partitions for its assets only in version 3.2, in 2026.
- **It is Python**, like the loads and the checks, and it reads a dbt project as one asset for each model.

What speaks against it: Dagster needs several processes and a database, and used 813 MB while idle in the measurement of [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md). Airflow is also more widely used. That is why both others were added later, and why the default is only a default.

## Consequences

- One asset, or an asset and all that depends on it, can be run on its own.
- The core used Dagster's own types at first. [ADR 0041](0041-capability-primitives-and-orchestrator-adapters.md) replaced them with `AssetSpec` and made Dagster an adapter. The idea of assets stayed, so Airflow ([ADR 0123](0123-airflow-as-a-second-orchestrator.md)) and DBOS ([ADR 0136](0136-dbos-as-an-orchestrator-without-services.md)) run the same projects.
- An orchestrator that thinks in tasks needs an adapter that turns assets into tasks.

## Alternatives considered

- **Keep the jobs.** Rejected for the reasons above.
- **Airflow or Prefect.** No comparison was recorded at the time. See the reasons above.

## Related

- [ADR 0178](0178-steps-on-threads-and-retries-that-can-help.md): how a run executes its steps
