# Run phlo on Airflow

This guide runs a phlo project's assets, checks and schedules on Apache Airflow instead of Dagster: either the Airflow phlo starts in its own stack, or an Airflow your team already runs. Your workflow code does not change.

phlo-airflow is a preview package. What it does not do yet is listed under [Limits](#limits).

## Start a project on Airflow

```bash
uvx --from "phlo[defaults]" phlo init shop --orchestrator airflow
cd shop && uv sync
uv run phlo services init && uv run phlo services start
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
uv run phlo materialize dlt_orders                  # one asset
uv run phlo materialize "+daily_revenue"            # and everything upstream
uv run phlo materialize "dlt_orders+" -p 2026-12-01,2026-12-02
uv run phlo materialize --select group:shop --partition-range 2026-12-01..2026-12-07 --keep-going
uv run phlo status                                  # latest run of each asset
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

## Watch and run it from the Observatory

The Observatory works the same on Airflow: assets, pipelines (one per DAG), runs with their steps and task logs, schedules, partitions and quality-check history, and the Materialize, Backfill, Retry, Cancel and schedule pause/resume buttons. phlo-api reads Airflow's REST API (`AIRFLOW_API_URL`, default `http://airflow:8080`) and the asset descriptions phlo stores in Airflow, so it needs no access to your workflow code.

A few things follow from how Airflow runs work:

- A run always runs every asset of its DAG, so selecting part of a run group is refused, as is rebuilding downstream assets that live in other DAGs.
- Cancel marks the run failed with a "Cancelled by phlo" note, and the Observatory shows it as cancelled. Retry reruns only the failed tasks.
- A Write-Audit-Publish batch is retried with a new `phlo materialize`, not Retry.
- History lasts as long as Airflow keeps its runs and logs.

On your own Airflow with an auth manager other than the simple one, give phlo-api an account with `AIRFLOW_API_USERNAME` and `AIRFLOW_API_PASSWORD`.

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

The `phlo_platform_wap` DAG publishes the batch a minute or so later, once every run succeeded and no blocking check failed. Assets declared with `approve=True` wait for `phlo wap approve`, as on Dagster. `phlo_platform_wap_cleanup` removes old staging refs hourly. A DAG run started from Airflow's UI refuses to write: it has no prepared launch.

Schedules and `watch=` keep running under WAP through batch DAGs that prepare the launch themselves:

- Assets sharing a `cron` form one `phlo_wap_cron_<hash>` DAG. Each tick runs `start_batch` (prepares the staging ref), then each asset's DAG in dependency order, then `finish_batch`, so the tick is one batch published as one commit. Partitioned assets build the newest complete day at the tick.
- A watched asset's `phlo_watch_<key>` DAG starts the same kind of batch for the asset and its `with_assets` when the source reports a new change key.

A batch's logical run ID derives from its trigger (the DAG and tick, or the DAG and change key), so a cleared or repeated trigger starts nothing. The publication commit names `schedule:phlo_wap_cron_<hash>` or `sensor:phlo_watch_<key>` as its author. Assets with `isolated_write` still run only from `phlo materialize`.

`phlo materialize --wait` waits after the runs until the batch is published, and exits zero only then. It prints the publication commit hash (`data.publication` in `--json`); otherwise the reason code is the report's failure reason (for example `asset_checks_failed` or `approval_required`), `airflow_run_failed`, or `wait_timeout` after `--timeout` seconds.

The batch's state lives in the project's `.phlo/wap-reports` folder, which `phlo materialize`, the tasks and the WAP DAGs all read and write. On your own Airflow, give the workers the same project folder (a shared volume), not a copy.

## Move a project from Dagster

Airflow doesn't know what Dagster loaded, so every day would look missing. Carry the record over:

```bash
uv run phlo migrate history save    # while the project still runs on Dagster
# select Airflow, regenerate and start the services, then:
uv run phlo migrate history load
```

Airflow then shows each asset and partition as loaded at the time it really happened. No DAG runs because of it. The same two commands move a project back.

## Limits

- Until phlo-airflow is released, the Airflow image is built locally from the package.
