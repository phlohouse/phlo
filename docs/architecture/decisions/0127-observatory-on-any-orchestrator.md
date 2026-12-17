# ADR 0127: The Observatory reads any orchestrator through a read model

## Status

Accepted (2026-12-17).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0123](0123-airflow-as-a-second-orchestrator.md) (Airflow as a second orchestrator) and [ADR 0124](0124-write-audit-publish-on-airflow.md) (Write-Audit-Publish on Airflow).

## Context

phlo-api read the Observatory's assets, jobs, runs, schedules, partitions, check history and run logs from Dagster's GraphQL API, and launched, retried and cancelled runs through it. On a project that runs on Airflow every data page failed with "Dagster is unavailable"; only the Query page and notebooks worked. Generated stacks also asserted the environment-pinned ref/tag contract only when services named `dagster` and `dagster-daemon` were present, so Observatory actions stayed off on Airflow.

## Decision

1. **A new capability family, `orchestrator_read_model`.** An orchestrator adapter declares one `OrchestratorReadModel` (`phlo.capabilities.orchestrator_reads`): neutral records for assets, materializations, runs, run events, step logs, jobs, schedules, check executions and partitions, and the actions launch, retry, cancel and schedule on/off. It names the features it implements; phlo-api answers HTTP 501 for a feature an orchestrator lacks.
2. **phlo-api uses the active orchestrator's read model when it has one.** It converts the neutral records into the same internal shapes the Dagster path produces, so every view, scope check and contract is shared. With no read model (Dagster today) the GraphQL path is unchanged.
3. **Airflow's read model uses its REST API v2 and the descriptors phlo stores in Airflow.** Each asset's Airflow `Asset` carries a `phlo` descriptor in `extra` (key, group, kinds, deps, metadata, checks, partitions, freshness, DAG); each write's metadata, partition and ref go on the asset event; in-band check results are an XCom of the materialize task, pushed before a failing check fails it. A phlo run id is `<dag_id>~<dag_run_id>`. Cancel marks the run failed with a "Cancelled by phlo" note (shown as cancelled); retry clears only failed tasks and is refused for WAP batches, which are retried with a new `phlo materialize`; a schedule is the DAG's pause flag. A launch must select every asset of its DAG, because an Airflow run always runs all of them.
4. **Adapters declare the ref/tag contract.** `OrchestratorAdapterPlugin.run_ref_tag_services()` names the services that together keep each run's `phlo/ref` tag; `phlo services init` asserts the contract when the stack runs all of them. `code_location()` names the location `phlo services init` writes as an environment's `dagster_location`.
5. **Refusals start nothing, so they can be retried.** An orchestrator refusal, a missing feature, a stale materialization plan or a run or schedule in the wrong state is a `MutationDeferred`: the idempotency journal no longer records an unknown outcome that blocked further actions on that asset, run or schedule.

## Consequences

- The Observatory's data pages and actions work on Airflow; Dagster keeps its existing behaviour.
- phlo-airflow no longer needs Apache Airflow to be imported by phlo-api: the runtime is the `phlo-airflow[runtime]` extra, and phlo-api gains an `airflow` extra.
- A rebuild-downstream materialization spanning several Airflow DAGs is refused (no single job runs it).
- Airflow keeps no logs or check history beyond its own retention.

## Alternatives considered

- **Translate Airflow into Dagster's GraphQL shapes inside phlo-airflow.** Rejected: it would tie every orchestrator to one vendor's schema.
- **Read assets from the project's code in phlo-api.** Rejected: phlo-api would need every workflow's dependencies; Airflow already holds what it parsed.
