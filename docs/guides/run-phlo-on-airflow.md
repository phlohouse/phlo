# Run phlo on Airflow

To run your loads and schedules, a lake uses Dagster, and a puddle or a pond uses DBOS. This guide uses Apache Airflow instead. phlo can start Airflow for you, or use one your team already has. Your own code stays the same.

This is a preview. See [Limits](#limits).

## Start a project on Airflow

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack lake --orchestrator airflow
cd shop
uv sync
uv run phlo services init
uv run phlo services start
```

To use DuckLake and DuckDB instead of Iceberg and Trino, replace `--stack lake` with `--stack puddle` or `--stack pond`. [Choose your stack](choose-your-stack.md) says what they are.

Open Airflow at `http://127.0.0.1:10016`. phlo starts three services for it:

| Service | Does |
| --- | --- |
| `airflow` | Shows the web page. Change its port with `AIRFLOW_PORT` |
| `airflow-dag-processor` | Reads your project and turns it into DAGs, Airflow's word for jobs |
| `airflow-scheduler` | Runs them |

Only your own machine can open the page, and it does not ask for a password. To add sign-in, run `phlo services init --auth`.

## What you see in Airflow

| In phlo | In Airflow |
| --- | --- |
| An asset | A DAG `phlo_<asset key>` with a `materialize` task |
| One source that writes several tables | One DAG for all of them |
| A declared check | A task after `materialize`; a failed blocking check fails the run |
| Links between assets | Airflow assets named `phlo://asset/<key>` |
| `cron=` | The DAG's timetable, in the project's [time zone](../concepts/assets-partitions-and-schedules.md#time-zone). Days missed while Airflow was down are [loaded by the next run](../reference/configuration.md#schedules) |
| Assets with the same `cron` that read each other | One DAG `phlo_cron_<number>`, which starts each asset's DAG once the ones it reads have succeeded |
| `max_retries=`, `retry_delay_seconds=`, `max_runtime_seconds=` | The task's retries, retry delay and timeout |
| Daily partitions | A `partition` setting on the run. A scheduled run loads the newest complete day, and days that were missed |
| `watch=` | A DAG `phlo_watch_<key>` that checks the source and starts the asset when it changed |
| `freshness_hours=` with `alerts:` set | `phlo_platform_alerts`, every minute |
| Retention policies | `phlo_platform_retention`, daily at 03:17 |
| `schedules.tidy` | `phlo_platform_tidy`, at that time |
| `schedules.heartbeat` | `phlo_platform_heartbeat`, every 5 minutes |

Two runs never write the same table at once. An error that would happen again every time, such as a wrong setting, fails without a retry.

## Run assets

```bash
# One asset
uv run phlo run dlt_orders

# One asset and everything it reads from
uv run phlo run "+daily_revenue"

# One asset and everything that reads it
uv run phlo run "dlt_orders+" -p 2026-12-01,2026-12-02

# A group of assets, for a week, carrying on if a day fails
uv run phlo run --select group:shop --partition-range 2026-12-01..2026-12-07 --keep-going

# Latest run of each asset
uv run phlo status
```

Assets run one after another, in the order they depend on each other. Without `--partition`, the latest complete day is loaded. You can also select by `kind:<kind>` or `tag:<key>=<value>`, or use `'*'` for every asset.

A failed run prints the cause:

```text
✗ phlo_dlt_refunds failed

  Cause   ConnectionError: refunds API is down
  Where   domains/shop/ingest/refunds.py:17

  phlo why dlt_refunds       see what changed since it last worked
  phlo logs --run 17b17440   see each step
```

`phlo logs` shows Airflow runs like Dagster ones: what is running, what failed and why, and each run's steps.

## Use Observatory

Observatory works as it does with Dagster. You can look at assets, runs, logs and schedules, and start, retry and cancel runs. A few things differ:

- A run always includes every asset in its DAG. You cannot run part of a group.
- Airflow shows a run you cancelled as failed, with the note "Cancelled by phlo". Observatory shows it as cancelled.
- Retry repeats only the tasks that failed.
- You see old runs for as long as Airflow keeps them.

## Use the Airflow you already run

You need Airflow 3.4. Install `phlo`, `phlo-airflow` and your project's packages on the machines that run Airflow, then add this file to your DAGs folder. Use your project's path:

```python
from phlo_airflow import phlo_dags

globals().update(phlo_dags("/opt/projects/shop"))
```

The Airflow workers must be able to reach your lakehouse:

1. Give them the same settings that phlo's own services have: `TRINO_HOST`, `NESSIE_HOST`, the storage settings and the project's secrets. You find them in `.phlo/.env` and `.phlo/secrets/.env`.
2. Make sure they can use names such as `minio` and `nessie`. Either run them on the same Docker network as phlo's services, or add the names to your DNS. Published ports on `localhost` are not enough: dbt models would work, but loading data would fail.

To let Observatory show these runs, set `AIRFLOW_API_URL` to your Airflow's address, and `AIRFLOW_API_USERNAME` and `AIRFLOW_API_PASSWORD` if it needs a sign-in.

## Check data before it goes live

[Write-audit-publish](../concepts/write-audit-publish.md) writes new data to a private copy and puts it live only when the checks pass. It works on Airflow too. Turn it on with `wap.enabled: true` in `phlo.yaml`. Everything you name in one command then goes live together:

```text
$ phlo run --select raw_orders+
Writing to a private copy, the branch pipeline-run-airflow-3f0c...
...
On a private copy. It goes live once the runs succeeded and the blocking checks passed.
```

The data goes live about a minute later, once every run has succeeded and no check has failed. To make a command wait for that, add `--wait`. In a script, it exits with status 0 only when the data is live.

- Start these runs with `phlo run`, not from Airflow's page. A run started there is refused.
- Assets with the same `cron` run and go live together.
- Assets with `approve=True` wait until someone runs `phlo wap approve`.
- Assets with `isolated_write` run only from `phlo run`, never from a schedule.
- A failed run cannot be repeated with Retry. Run `phlo run` again.
- On your own Airflow, all workers must use the same project folder, on a shared disk. Separate copies do not work.

## Move a project from Dagster

Airflow does not know which days Dagster has loaded. While the project still runs on Dagster, save that record:

```bash
uv run phlo migrate history save
```

Then switch the project to Airflow:

1. In `pyproject.toml`, replace `phlo[lake,dagster]` with `phlo[lake,airflow]`. An older project may have `phlo[defaults]` there instead, which means the same. Replace that.
2. In `phlo.yaml`, set `PHLO_ORCHESTRATOR: airflow` under `env:`.
3. Install the packages and start the services again:

```bash
uv sync
uv run phlo services init --force
uv run phlo services start
uv run phlo migrate history load
```

The last command tells Airflow which days are loaded, and when. It does not run anything. The same steps take a project back to Dagster.

## Limits

- The first start takes longer, because the Airflow image is built on your machine until `phlo-airflow` is released.
