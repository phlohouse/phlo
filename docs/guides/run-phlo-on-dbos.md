# Run phlo without Docker on DBOS

This guide runs a phlo project on one machine with nothing else started: no Docker, no orchestrator server, no web services. Tables are DuckLake files on disk, queries run in DuckDB, and [DBOS](https://github.com/dbos-inc/dbos-transact-py), a Python library, keeps track of runs in a database file. Your workflow code does not change.

phlo-dbos is a preview package. What it does not do is listed under [Limits](#limits).

## Start a project

```bash
uvx --from "phlo[defaults]" phlo init notes --orchestrator dbos --template csv-batch
cd notes && uv sync
uv run phlo materialize dlt_events
uv run phlo duckdb query "select * from lake.raw.events limit 10"
```

`--orchestrator dbos` starts on the DuckLake stack, depends on `phlo[ducklake-core,dbos]` and writes `PHLO_ORCHESTRATOR: dbos` to `phlo.yaml`. The Iceberg lakehouse stack needs its services, which are reached from inside Docker, so `phlo init` refuses `--stack lakehouse` with DBOS.

## Run assets

```bash
uv run phlo materialize dlt_orders                  # one asset
uv run phlo materialize "+daily_revenue"            # and everything upstream
uv run phlo materialize "dlt_orders+" -p 2026-12-01,2026-12-02
uv run phlo materialize --select group:shop --partition-range 2026-12-01..2026-12-07 --keep-going
uv run phlo materialize "+daily_revenue" --dry-run  # what would run
uv run phlo status                                  # latest run of each asset
uv run phlo logs --run 17b17440                     # what a run did, and why it failed
```

Assets run in the command's own process. Those that do not depend on each other run side by side, up to `PHLO_DBOS_MAX_CONCURRENCY` (8) at once. An asset whose upstream failed is skipped and the others carry on.

| On the asset | What happens |
| --- | --- |
| `max_retries=`, `retry_delay_seconds=` | A failure that can be temporary is tried again after the delay |
| `max_runtime_seconds=` | The asset is stopped at the limit and fails |
| A check | Runs after the asset; a failed blocking check fails it and skips what is downstream |
| Partitions | One run per partition, in order; without `--partition`, the latest complete day |

Two runs never write one asset at the same time: the second waits, and says so.

Press Ctrl-C to cancel a run.

## When a run is interrupted

Each finished step is saved. If the process is killed or the machine restarts, carry on with:

```bash
uv run phlo materialize --resume
```

Finished assets are not built again. The one that was running starts over, as it would on a retry. A running `phlo worker` does this by itself for the runs it started, and for runs you started in a terminal within the last day.

A resumed run does what was asked when it started. If the project has changed so much that an asset or check in it is gone, that part fails and says so.

## Run schedules

Cron schedules, `watch=`, freshness alerts and retention policies need one process that stays up:

```bash
uv run phlo worker
```

```text
12:28:23 Worker ready
         schedule 0 6 * * * (UTC), next 2026-12-23 06:00: dlt_orders, daily_revenue
         watch dlt_files: dlt_files
```

- Assets with the same `cron` run together as one run, upstream first. Times are in UTC.
- If the last run of a schedule is still going when the next one is due, the next waits for it. Times missed while the worker was down become one run when it is back.
- When you change a workflow, a setting or a secret, the worker loads the project again. Runs that are under way carry on.
- Each run is a process of its own, at most `PHLO_DBOS_MAX_LAUNCHES` (4) at once. One that crashes does not take the worker with it.
- A run whose process dies five times is marked failed.
- Stopping the worker stops its runs. They carry on when it starts again.

Only one worker runs per project; a second one refuses to start.

To keep it up on a Linux server, let systemd run it:

```ini
# /etc/systemd/system/phlo-notes.service
[Unit]
After=network-online.target

[Service]
User=phlo
WorkingDirectory=/srv/notes
ExecStart=/srv/notes/.venv/bin/phlo worker
Restart=always
TimeoutStopSec=60

[Install]
WantedBy=multi-user.target
```

## Send alerts

Set `alerts:` in `phlo.yaml` as described in [Send alerts](send-alerts.md), without the `phlo services` commands. Failed runs and checks are sent from whichever process ran them. Alerts about stale assets come from `phlo worker`.

## Settings

Set these under `env:` in `phlo.yaml`, or as project secrets.

| Setting | Default | Meaning |
| --- | --- | --- |
| `PHLO_DBOS_DATABASE_URL` | a SQLite file, `.phlo/dbos/runs.sqlite` | Where runs, their finished steps and schedules are kept |
| `PHLO_DBOS_MAX_CONCURRENCY` | `8` | Assets one run builds at the same time |
| `PHLO_DBOS_MAX_LAUNCHES` | `4` | Runs the worker has going at the same time |
| `PHLO_DBOS_HISTORY_DAYS` | `90` | Days finished runs are kept; each asset's newest run always stays |

SQLite is enough for one machine. Use Postgres when the project runs from several machines, so that they see each other's runs and never write one asset at once:

```bash
uv run phlo secrets set PHLO_DBOS_DATABASE_URL   # postgresql://user:password@host/database
```

The database user needs to be able to create schemas. Several projects can share the database: each has its own schema, named after the project. The lake must be shared too: see [Run locally with DuckLake and DuckDB](run-locally-with-ducklake.md) for a Postgres catalogue and data in a bucket.

If Postgres goes away, runs stop at once, because another machine may take over their work. The worker waits for the database to come back and carries on with them.

## Move an existing project

A DuckLake project on Dagster moves by changing its dependency to `phlo[ducklake-core,dbos]` and setting `PHLO_ORCHESTRATOR: dbos` under `env:` in `phlo.yaml`. Tables stay where they are. Run history and schedule positions do not move: each schedule starts from its next time.

## Limits

- Only the DuckLake stack is supported. Iceberg, Nessie and Trino projects need Dagster or Airflow.
- Write-Audit-Publish (`wap.enabled`) and `approve=` holds are refused.
- The Observatory's run pages do not show DBOS runs. Use `phlo status` and `phlo logs`.
