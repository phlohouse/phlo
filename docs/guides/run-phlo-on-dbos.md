# Run phlo without Docker on DBOS

This guide runs a phlo project on one machine with nothing else started: no Docker, no orchestrator server, no web services. Tables are DuckLake files on disk, queries run in DuckDB, and [DBOS](https://github.com/dbos-inc/dbos-transact-py), a Python library, keeps track of runs in a database file. Your workflow code does not change.

A project on the Iceberg lakehouse stack can use DBOS too. It still needs Docker for its catalogue and query engine, with one small service in place of Dagster's: see [Use DBOS with the lakehouse stack](#use-dbos-with-the-lakehouse-stack).

phlo-dbos is a preview package. What it does not do is listed under [Limits](#limits).

## Start a project

```bash
uvx --from "phlo[defaults]" phlo init notes --orchestrator dbos --template csv-batch
cd notes && uv sync
uv run phlo materialize dlt_events
uv run phlo duckdb query "select * from lake.raw.events limit 10"
```

`--orchestrator dbos` starts on the DuckLake stack, depends on `phlo[ducklake-core,dbos]` and writes `PHLO_ORCHESTRATOR: dbos` to `phlo.yaml`.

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

## Use DBOS with the lakehouse stack

```bash
uvx --from "phlo[defaults]" phlo init shop --orchestrator dbos --stack lakehouse
cd shop && uv sync
uv run phlo services init && uv run phlo services start
uv run phlo materialize dlt_events
```

The catalogue and the query engine are reached from inside Docker, so this project enables one service more in `phlo.yaml`:

```yaml
services:
  dbos-worker:
    enabled: true
```

`dbos-worker` runs `phlo worker`, and your assets run there too. You type the same commands on your machine: `phlo materialize` and `phlo status` hand over to the container, and Ctrl-C reaches the run. Runs are kept in the stack's Postgres. Follow the worker with `phlo services logs dbos-worker`.

### Write-Audit-Publish and approvals

With `wap: {enabled: true}` in `phlo.yaml`, a run writes to a staging branch of its own. It is published as one commit once every asset succeeded and no blocking check failed:

```text
$ uv run phlo materialize dlt_events
Staging on pipeline-run-dbos-825a6e5e0b184c62884522dfd87f0b4c
Run 3c5e89cb for 2026-12-21: 1 asset
  dlt_events: started
  dlt_events: done (24 rows, 1 check)
Published to main at 81fc6c9f9d5dc45d84166b72622cddf149f3dfb9400736bf7618011352a88cc7
```

- The process that ran the assets publishes them, so there is nothing to wait for afterwards. All partitions of one command are published together.
- A run that failed exits with 1, says why, and leaves the published tables as they were.
- An asset with `approve=True` is staged and waits for `phlo wap approve` or the Observatory. The command exits with 0. With `--wait` it waits up to `--timeout` seconds for the run to be published or held, and exits with 0 only when it was published.
- A run waits while an earlier one of the same assets is not settled yet.
- A run that was interrupted carries on with the same staging branch.

The worker publishes what was approved later, and removes old staging branches every hour. See [Write-Audit-Publish](../concepts/write-audit-publish.md) for how publishing works.

### The Observatory

The Observatory shows and does the same as on Dagster: assets, runs with their steps and output, schedules, partitions and check history, and the buttons to materialize, backfill, retry, cancel and pause a schedule.

- Each schedule and each watched asset is a pipeline of its own. `materialize` is the pipeline of everything started by hand.
- What you start there is run by `dbos-worker`, within a second or two. It has to be running.
- Cancel stops every run of the same command, since they share a process.
- Retry builds the assets that failed or were skipped. A run under Write-Audit-Publish is started again instead.

## Send alerts

Set `alerts:` in `phlo.yaml` as described in [Send alerts](send-alerts.md), without the `phlo services` commands. Failed runs and checks are sent from whichever process ran them. Alerts about stale assets come from `phlo worker`.

## Settings

Set these under `env:` in `phlo.yaml`, or as project secrets.

| Setting | Default | Meaning |
| --- | --- | --- |
| `PHLO_DBOS_DATABASE_URL` | a SQLite file, `.phlo/dbos/runs.sqlite`; in `dbos-worker`, the stack's Postgres | Where runs, their finished steps and schedules are kept |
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

A DuckLake project on Dagster moves by changing its dependency to `phlo[ducklake-core,dbos]` and setting `PHLO_ORCHESTRATOR: dbos` under `env:` in `phlo.yaml`. Tables stay where they are. Take the record of loaded days along, or DBOS shows them as missing, and loading one again doubles its rows in a table with `merge_strategy="append"`:

```bash
uv run phlo migrate history save --local   # before the change, where Dagster ran with phlo dev
uv run phlo migrate history load           # after it
```

Leave out `--local` when Dagster ran in Docker. `phlo status` then shows those assets as `loaded`, at the time they were really written. The same two commands carry the record from DBOS to Dagster or Airflow.

The old orchestrator's list of runs and its schedule positions stay behind: each schedule starts from its next time.

A lakehouse project moves by depending on `phlo[lakehouse-core,dbos]` in place of `phlo[defaults]`, setting `PHLO_ORCHESTRATOR: dbos`, enabling `dbos-worker` as above, and running `phlo services init` and `phlo services start`.

## Limits

- Write-Audit-Publish and `approve=` holds need a catalogue with branches, such as the lakehouse stack's Nessie. DuckLake has none, so a DuckLake project with `wap.enabled` refuses to run.
- A project without services has no Observatory. Use `phlo status` and `phlo logs`.
- Until phlo-dbos is released, the `dbos-worker` image is built on your machine from the package.
