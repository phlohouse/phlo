# ADR 0124: Write-Audit-Publish on Airflow

## Status

Accepted (2026-12-17).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0123](0123-airflow-as-a-second-orchestrator.md) (Airflow as a second orchestrator) and [ADR 0093](0093-approval-before-publish.md) (approval before publish).

## Context

ADR 0123 refused Write-Audit-Publish (WAP) runs and `approve=` holds on Airflow, because the launch, verification, promotion and cleanup code lived in phlo-dagster and assumed one Dagster run per launch. On Airflow a `phlo materialize` is several DAG runs, one per asset or run group, started in dependency order, and a downstream asset must read what its upstream just staged.

## Decision

1. **WAP launch, verification, promotion and cleanup are orchestrator-neutral.** They moved from phlo-dagster to `phlo.orchestrators.wap` (`context`, `launch`, `promotion`). Promotion and cleanup read an orchestrator through a `WapRunStore`: its finished runs, the runs carrying a logical WAP run id, each run's check outcomes and its run evidence. Dagster's sensors and Airflow's platform DAGs call the same functions.
2. **One `phlo materialize` on Airflow is one staged batch.** Before any DAG starts, the launcher prepares one staging ref for the whole selection and registers a batch id (`airflow-batch-...`) as the launch's physical run. Every DAG run carries the launch's tags plus `phlo/airflow_batch`, and every task verifies the sealed launch before it writes. A run started any other way (Airflow's UI, a schedule) has no sealed launch and writes nothing.
3. **A batch is judged as a whole.** It is finished when the launcher recorded its DAG runs and all of them have finished; it succeeded only when every one did. Check outcomes come from the tasks' summaries, keep their severity, and checks under `require_candidate_bound_checks` carry the candidate hash they audited. A batch whose launcher died is failed an hour after its last run finished, so it is never published.
4. **Promotion is a platform DAG.** With `wap.enabled`, `phlo_platform_wap` runs every minute and `phlo_platform_wap_cleanup` hourly; `approve=` assets are held for a person exactly as on Dagster (`phlo wap approve`).

## Consequences

- WAP and `approve=` projects can run on Airflow; schedules and `watch=` stay off under WAP, as on Dagster.
- The persisted launch field keeps its `dagster_run_id` name so existing reports still verify.
- Airflow runs have no mutable tags, so a promoted batch is recorded in its WAP report only.

## Alternatives considered

- **One staging ref per DAG run.** Rejected: a downstream asset would read published data rather than its upstream's staged write, and a selection could be half published.
- **Keep WAP in each adapter.** Rejected: promotion is the part that must not differ between orchestrators.
