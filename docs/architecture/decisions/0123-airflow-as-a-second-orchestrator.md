# ADR 0123: Airflow as a second orchestrator

## Status

Accepted (2026-12-16).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0041](0041-capability-primitives-and-orchestrator-adapters.md) (capability primitives and orchestrator adapters).

## Context

Many teams that could use phlo already run Apache Airflow and will not run a second scheduler next to it. Phlo's assets, checks, schedules and policies are capability specs (`AssetSpec`, `RunSpec`, `AssetCheckSpec`, `RunGroupSpec`, `WatchSpec`) that an `OrchestratorAdapterPlugin` turns into an orchestrator's objects, so a second orchestrator is an adapter, not a fork. Until now only Dagster had one, and several pieces of core assumed Dagster by name: the services that run as the host user, the services restarted after `phlo services add`, the container the dbt compile hook execs into, and the `phlo materialize` command.

## Decision

1. **A `phlo-airflow` package is the Airflow adapter.** Each asset becomes one DAG (`phlo_<asset key>`) with a `materialize` task; a provider group (one source landing several tables) becomes one DAG and task. Declared checks are tasks after it; a failed blocking check fails the run. Each task's outlet is the asset's Airflow `Asset` (`phlo://asset/<key>`), so Airflow draws phlo's lineage.
2. **Policies map onto Airflow's own settings.** `cron` is a cron timetable in UTC with no catch-up; retries, retry delay and `max_runtime_seconds` are the task's settings; one run at a time per DAG. Daily partitions come from the run's conf (`phlo materialize --partition`) or, for a scheduled run, the newest complete day in the partition's time zone, as on Dagster. `watch=` is a polling DAG that starts the asset's DAG and its followers. Freshness alerts and retention are two platform DAGs, present only when the project uses them.
3. **The run rules are shared, not copied.** Isolated-write verification, the `approve=` refusal, retry classification, group planning, partition keys and workflow loading moved from the Dagster package into `phlo.orchestrators`, and both adapters call them.
4. **`phlo init --orchestrator airflow` swaps Dagster out.** The stack's extra becomes its orchestrator-free twin (`lakehouse-core`, `ducklake-core`) plus `airflow`, and `PHLO_ORCHESTRATOR: airflow` goes in `phlo.yaml`. A project with exactly one orchestrator installed needs no setting. The stack runs Airflow's API server, scheduler (LocalExecutor) and DAG processor on the project's Postgres, with generated secrets.
5. **The CLI follows the active orchestrator.** A CLI plugin can bind itself to an orchestrator; only the active orchestrator's commands are offered, so `phlo materialize` and `phlo status` are Airflow's on an Airflow project. Airflow's `phlo materialize` resolves the selection (keys, `key+`, `+key`, `group:`, `kind:`, `tag:`), starts the DAG runs upstream first and waits for each.
6. **Core names no orchestrator's services.** A service declares `host_identity` in its service.yaml when it installs the mounted project as root and then runs as the host user; the generator labels it, and host-override repair, execs and `phlo services add` restarts read that. The dbt compile hook execs into the active orchestrator's exec service.
7. **Fail closed where Airflow cannot do what Dagster does yet.** Write-Audit-Publish candidates and `approve=` holds are refused on Airflow with a message naming the setting to change, and a WAP-enabled project gets no automatic schedules, rather than publishing unstaged data.
8. **Runs report like Dagster runs.** Tasks run inside phlo's run and step telemetry and flush it before the task process ends; each DAG run's success and failure callbacks emit `pipeline.run`, so `phlo logs` and the observer see the run's result. Run ids shaped `<kind>__<detail>` (Airflow's) get hash-based short ids so each still names one run.

## Consequences

- A team on Airflow runs the same workflow code; DAGs appear in their Airflow UI with phlo's tags, lineage and retries.
- `apache-airflow` 3.4 needs FastAPI 0.142 or later, so the workspace moved to FastAPI 0.168; phlo-api's route table now reads lazily included routers.
- The package is preview: the Observatory's run pages (launch, retry, cancel, backfill, run history) still used Dagster's API until [ADR 0127](0127-observatory-on-any-orchestrator.md). WAP staging and approval holds came later ([ADR 0124](0124-write-audit-publish-on-airflow.md)).
- The image is built locally until phlo-airflow is published with the next release.

## Alternatives considered

- **Airflow triggers phlo's Dagster runs (an operator calling `phlo materialize`).** Rejected: the team would still run Dagster, which is what they want to avoid, and Airflow would see one opaque task.
- **One DAG for the whole project.** Rejected: schedules, retries and concurrency are per asset in phlo, and a single DAG would rerun everything to rebuild one table.
- **Generate DAG files into the project.** Rejected: generated files drift from the workflow code; one DAG file that loads the project keeps Airflow in step with it.
