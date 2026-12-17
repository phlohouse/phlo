### Added
- phlo-airflow: run a project's assets, checks and schedules on Apache Airflow 3.4 instead of Dagster (preview). Each asset becomes a DAG with its checks, cron schedule, retries, partitions and lineage; `watch=`, freshness alerts and retention get their own DAGs.
- phlo: `phlo init --orchestrator airflow` starts a project on Airflow (the stack's extra without Dagster, plus `airflow`).
- phlo: `phlo materialize` and `phlo status` come from the active orchestrator; on Airflow they start and await the selected DAG runs and print a failed run's cause.

### Changed
- phlo: a service.yaml can name the `orchestrator` it belongs to; such a service is a default only while that orchestrator is active, so installing a second orchestrator's package adds none of its services to the stack.
- phlo: a service declares `host_identity` in its service.yaml to run as the host user; core no longer names Dagster's services for that, for restarts after `phlo services add`, or for the dbt compile hook.
- phlo: run rules shared by orchestrators (isolated-write checks, approval refusal, retry classification, run groups, partition keys, workflow loading) moved from phlo-dagster into `phlo.orchestrators`.
- phlo-api: FastAPI 0.142 or later (Airflow 3.4 needs it); the route table reads lazily included routers.

### Fixed
- phlo: `phlo logs` gives runs whose ids share their start (Airflow's `manual__<time>`) distinct short ids.
- phlo: discovery fails when a provider the project uses cannot set up (for example a dbt project whose manifest cannot be built) instead of quietly leaving its assets out.
- phlo-dbt: dbt runs from the interpreter's environment, so a scheduler started without its virtual environment on PATH still finds it; a failed parse is logged with dbt's output.
- phlo-observatory: Vite 8.4 (fixes a critical advisory in 8.3.5).
- phlo-api: moving the unversioned routes to /api/v1 no longer empties the routers it unmounts them from, so a router included in another app (or a test) keeps its routes.
- phlo: the Dagster console-level sweep no longer fails a run when a live object resolves its class lazily (Airflow's operators import cloudpickle that way).
