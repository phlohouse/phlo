# phlo-airflow

Apache Airflow as the orchestrator of a phlo project, instead of Dagster.

Each asset becomes an Airflow DAG with its checks as tasks, its cron schedule,
retries, timeout, daily partitions and lineage (the asset's Airflow `Asset`).
Provider groups share one DAG; `watch=`, freshness alerts and retention get DAGs
of their own. `phlo materialize` and `phlo status` start and read the runs.

## Start a project on Airflow

```bash
phlo init shop --orchestrator airflow
cd shop && uv sync
phlo services init && phlo services start
phlo materialize "+daily_revenue"
```

The stack runs Airflow's API server (UI on `http://127.0.0.1:10016`),
scheduler and DAG processor on the project's Postgres.

## Use an Airflow you already run

With phlo, phlo-airflow and the project installed where Airflow parses DAGs and
runs tasks, one DAG file loads the project:

```python
from phlo_airflow import phlo_dags

globals().update(phlo_dags("/opt/projects/shop"))
```

## Limits

<<<<<<< HEAD
Preview. The Observatory works on Airflow with a few limits. See the
=======
Preview. The Observatory's run pages still need Dagster. See the
>>>>>>> origin/main
[guide](../../docs/guides/run-phlo-on-airflow.md) and
[ADR 0123](../../docs/architecture/decisions/0123-airflow-as-a-second-orchestrator.md) and
[ADR 0127](../../docs/architecture/decisions/0127-observatory-on-any-orchestrator.md).
