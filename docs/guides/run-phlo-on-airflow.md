# Run phlo on Airflow

This guide runs a phlo project's assets, checks and schedules on Apache Airflow instead of Dagster: either the Airflow phlo starts in its own stack, or an Airflow your team already runs. Your workflow code does not change.

phlo-airflow is a preview package. What it does not do yet is listed under [Limits](#limits).

## Start a project on Airflow

```bash
phlo init shop --orchestrator airflow
cd shop && uv sync
phlo services init && phlo services start
```

`--orchestrator airflow` depends on `phlo[lakehouse-core,airflow]` (the default stack without Dagster) and writes `PHLO_ORCHESTRATOR: airflow` to `phlo.yaml`. `--stack ducklake --orchestrator airflow` does the same for the DuckLake stack.

The stack then runs three Airflow services on the project's Postgres, with credentials `phlo services init` generates:

| Service | Does |
| --- | --- |
| `airflow` | API server and UI on `http://127.0.0.1:10016` (`AIRFLOW_PORT`); creates and migrates Airflow's database |
| `airflow-dag-processor` | Parses the project into DAGs |
| `airflow-scheduler` | Runs them (LocalExecutor); `phlo materialize` runs here |

The UI is published on the loopback address only and has no sign-in of its own. With the sign-in gateway in the stack (`phlo services init --auth`), it is published through the gateway instead, after sign-in.

## What your assets become

| phlo | Airflow |
| --- | --- |
| An asset | A DAG `phlo_<asset key>` with a `materialize` task |
| A provider group (one source landing several tables) | One DAG and task for the group |
| A declared check | A task after `materialize`; a failed blocking check fails the run |
| Lineage | The task's outlet is the asset's Airflow `Asset` (`phlo://asset/<key>`) |
| `cron=` | A cron timetable in UTC, no catch-up |
| `max_retries=`, `retry_delay_seconds=`, `max_runtime_seconds=` | The task's retries, retry delay and timeout |
| Daily partitions | The run's `partition` conf; a scheduled run takes the newest complete day |
| `watch=` | A DAG `phlo_watch_<key>` that polls the source and starts the asset's DAG, then its `with_assets` |
| `freshness_hours=` with `alerts:` set | `phlo_platform_alerts`, every minute |
| Retention policies | `phlo_platform_retention`, daily at 03:17 UTC |

Each DAG allows one run at a time, so two runs never write one table at once. Errors that phlo knows are permanent (a bad configuration, a refused write) fail the task without retrying.

## Run assets

```bash
phlo materialize dlt_orders                  # one asset
phlo materialize "+daily_revenue"            # and everything upstream
phlo materialize "dlt_orders+" -p 2026-12-01,2026-12-02
phlo materialize --select group:shop --partition-range 2026-12-01..2026-12-07 --keep-going
phlo status                                  # latest run of each asset
```

Selections take asset keys separated by commas or spaces, `key+` (and downstream), `+key` (and upstream), `group:<name>`, `kind:<kind>` and `tag:<key>=<value>`. Runs go upstream first and each is awaited before the next starts. Partitioned assets run once per partition; an omitted `--partition` builds the latest complete day, as on Dagster.

A failed run prints its cause from the run journal:

```text
phlo_dlt_refunds failed (tasks: materialize)
  Cause: ConnectionError: refunds API is down
  Raised at workflows/ingestion/shop/refunds.py:17 in refunds
  More: phlo logs --run 17b17440
```

`phlo logs` shows Airflow runs like Dagster ones: what is running, what failed and why, and each run's steps.

## Use the Airflow you already run

Install phlo, phlo-airflow and the project where your Airflow parses DAGs and runs tasks, then add one DAG file:

```python
from phlo_airflow import phlo_dags

globals().update(phlo_dags("/opt/projects/shop"))
```

`phlo_dags()` without an argument reads the project folder from `PHLO_PROJECT_PATH`, else the working directory. Tasks reach the lakehouse with the same settings the phlo stack gives its services (`TRINO_HOST`, `NESSIE_HOST`, the object store variables and the project's secrets), so set those in your workers' environment. Airflow 3.4 is required.

Workers must also reach the services by the names the stack uses inside its network. The Iceberg catalogue hands out file locations on the object store's in-stack address (for example `http://minio:9000`), so a worker that only sees the published loopback ports can run dbt models through Trino but fails when it reads or writes Iceberg files itself, as dlt ingestion does. Run the workers on the stack's Docker network, or point those names at the services in your own DNS.

## Write-Audit-Publish and approvals

With `wap.enabled: true`, `phlo materialize` stages the whole selection on one staging ref, so each asset reads what its upstream just staged:

```text
$ phlo materialize --select raw_orders+
Staging on pipeline-run-airflow-3f0c... (Write-Audit-Publish)
...
Staged; phlo publishes once the runs succeeded and blocking checks passed.
```

The `phlo_platform_wap` DAG publishes the batch a minute or so later, once every run succeeded and no blocking check failed. Assets declared with `approve=True` wait for `phlo wap approve`, as on Dagster. `phlo_platform_wap_cleanup` removes old staging refs hourly. Schedules and `watch=` are off under WAP, and a DAG run started from Airflow's UI refuses to write: start WAP runs with `phlo materialize`.

The batch's state lives in the project's `.phlo/wap-reports` folder, which `phlo materialize`, the tasks and the WAP DAGs all read and write. On your own Airflow, give the workers the same project folder (a shared volume), not a copy.

## Limits

- The Observatory's run pages (launch, retry, cancel, backfill, run history) still talk to Dagster.
- Until phlo-airflow is released, the Airflow image is built locally from the package.
