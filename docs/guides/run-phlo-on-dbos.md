# Run phlo on DBOS

Something has to start your loads, retry them when they fail, and run them on a schedule. Phlo calls that the orchestrator. [DBOS](https://github.com/dbos-inc/dbos-transact-py) is the lightest one: a Python library that keeps its records in a database file, with no server to run. Your own code is the same as on Dagster or Airflow.

A [puddle or a pond](run-a-puddle-or-pond.md) uses DBOS from the start. This guide says how to work with it, and how to use it on a lake.

This is a preview. See [Limits](#limits).

> Phlo 0.20 does not have DBOS yet. Until the next release, [install the newest version](../getting-started/install.md#use-the-newest-version-before-it-is-released).

## Start a project

This makes a puddle, which needs no Docker:

```bash
uvx --python 3.14 --from "phlo[defaults]" phlo init notes --stack puddle --template csv-batch
cd notes
uv sync
uv run phlo materialize dlt_events
uv run phlo duckdb query "select * from raw.events limit 10"
```

## Run assets

An asset is a table that Phlo builds. Name the one you want:

```bash
# One asset
uv run phlo materialize dlt_orders

# One asset and everything it reads from
uv run phlo materialize "+daily_revenue"

# One asset and everything that reads it, for two days
uv run phlo materialize "dlt_orders+" -p 2026-12-01,2026-12-02

# A group of assets, for a week, carrying on if a day fails
uv run phlo materialize --select group:shop --partition-range 2026-12-01..2026-12-07 --keep-going

# Only show what would run
uv run phlo materialize "+daily_revenue" --dry-run
```

Without a day, the latest complete day is loaded. Press Ctrl-C to cancel.

Then see what happened:

```bash
# The latest run of each asset
uv run phlo status

# Only what failed, never ran or is too old
uv run phlo status --stale

# One run, and why it failed
uv run phlo logs --run 17b17440
```

Assets that do not depend on each other run at the same time. If one fails, the assets that read it are skipped and the others carry on. Two runs never write the same asset at once: the second one waits.

These arguments on an asset work as on Dagster:

| Argument | What happens |
| --- | --- |
| `max_retries=`, `retry_delay_seconds=` | An error that may go away, such as a lost connection, is tried again after the delay |
| `max_runtime_seconds=` | The asset is stopped at that limit and fails |

## Continue after an interruption

If the command was killed or the machine restarted, continue where it stopped:

```bash
uv run phlo materialize --resume
```

Finished assets are not built again. The one that was running starts over.

## Run schedules

Schedules only run while this command does. On a pond it already runs in Docker, so you can skip this section.

```bash
uv run phlo worker
```

It prints what it will run, and when:

```text
12:28:23 Worker ready
         schedule 0 6 * * * (UTC), next 2026-12-23 06:00: dlt_orders, daily_revenue
         watch dlt_files: dlt_files
```

The worker runs everything that happens by itself: `cron=` schedules, `watch=`, alerts about late tables, tidying, and retention policies.

- Times are in the project's [time zone](../concepts/assets-partitions-and-schedules.md#time-zone), which is UTC until you choose one.
- Assets with the same `cron` run together, in the order they depend on each other.
- If a run is still going when the next one is due, the next one waits.
- If the worker was stopped for a while, it makes up the missed times. It loads each day that was missed, oldest first, and builds the models once at the end. Tables without days that those loads read are loaded before them. It looks back [seven days](../reference/configuration.md#schedules), unless you choose another number.
- The same happens after you pause a schedule: the next run also loads the days of the pause. If you do not want those, set `catch_up_days: 0`.
- If a `watch` does not answer within five minutes, Phlo tells you once and tries again later. The other watches go on.
- When you change your code or settings, the worker picks them up by itself.
- When you stop the worker, its runs stop too. They continue when you start it again.

You can run one worker per project.

### Keep the worker running

Add the worker as a service, start it, and let it start again after a reboot:

```bash
uv run phlo services add dbos-worker
uv run phlo services start
uv run phlo services boot enable
```

It needs no `sudo`. On Linux and macOS it adds a line to your own list of scheduled commands, called the crontab. On Windows it uses Task Scheduler. `uv run phlo services boot disable` takes it back.

## Use DBOS on a lake

A lake normally uses Dagster. To use DBOS there, name it when you create the project:

```bash
uvx --python 3.14 --from "phlo[defaults]" phlo init shop --stack lake --orchestrator dbos
cd shop
uv sync
uv run phlo services init
uv run phlo services start
uv run phlo materialize dlt_events
```

One small service, `dbos-worker`, replaces Dagster's. It runs your schedules and your assets. You type the same commands as above, and they are passed on to it. To follow what it does, run `uv run phlo services logs dbos-worker`.

### Write-Audit-Publish and approvals

[Write-audit-publish](../concepts/write-audit-publish.md) writes new data to a private copy and publishes it only when the checks pass. It needs a lake. Turn it on in `phlo.yaml`:

```yaml
wap:
  enabled: true
```

Everything you name in one command is then published together:

```text
$ uv run phlo materialize dlt_events
Staging on pipeline-run-dbos-825a6e5e0b184c62884522dfd87f0b4c
Run 3c5e89cb for 2026-12-21: 1 asset
  dlt_events: started
  dlt_events: done (24 rows, 1 check)
Published to main at 81fc6c9f9d5dc45d84166b72622cddf149f3dfb9400736bf7618011352a88cc7
```

- If a run fails, the published tables stay as they were, and the command exits with status 1.
- An asset with `approve=True` waits until someone approves it, with `phlo wap approve` or in Observatory. The worker then publishes it.
- To make a script wait until the data is published, add `--wait`. It then exits with status 0 only when it was published.

### Observatory

[Observatory](set-up-observatory-locally.md) works as it does with Dagster. You can look at assets, runs, checks and schedules, start, retry and cancel runs, and pause a schedule. A few things differ:

- What you start by hand appears under one pipeline, called `materialize`.
- Cancel stops every run that the same command started.
- Retry builds only the assets that failed or were skipped. With write-audit-publish, it starts the whole run again.

## Send alerts

Follow [Send alerts](send-alerts.md). On a puddle, skip the `phlo services` commands there. Alerts about old data and unusual loads are sent only while `phlo worker` runs.

## Run on several machines

By default, a puddle keeps its record of runs in a file. When several machines work on the same project, keep it in a PostgreSQL database that they can all reach. They then see each other's runs, and never write the same asset at once.

Store the address as a secret on each machine, in the form `postgresql://USER:PASSWORD@HOST/DATABASE`:

```bash
uv run phlo secrets set PHLO_DBOS_DATABASE_URL
```

The database user must be allowed to create schemas. Several projects can use one database, because each gets its own schema.

The machines must also share the tables: see [Share a lake between machines](run-a-puddle-or-pond.md#share-a-lake-between-machines).

If the database cannot be reached, runs stop at once. The worker waits until it is back and continues them.

## Settings

You rarely need these. Set them under `env:` in `phlo.yaml`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `PHLO_DBOS_DATABASE_URL` | `.phlo/dbos/runs.sqlite`, or the stack's PostgreSQL in Docker | Where the record of runs is kept. It holds a password, so store it as a secret |
| `PHLO_DBOS_MAX_CONCURRENCY` | `8` | How many assets one run builds at the same time |
| `PHLO_DBOS_MAX_LAUNCHES` | `4` | How many runs the worker has going at the same time |
| `PHLO_DBOS_HISTORY_DAYS` | `90` | How many days finished runs are kept. The newest run of each asset is always kept |

## Move a project from Dagster

DBOS does not know which days Dagster has loaded, so take that record along.

1. While the project still runs on Dagster, save the record. If you run Dagster yourself with `phlo dev`, add `--local`:

   ```bash
   uv run phlo migrate history save
   ```

2. In `pyproject.toml`, change the `phlo` dependency:

   | Stack | From | To |
   | --- | --- | --- |
   | Puddle | `phlo[puddle,dagster]` | `phlo[puddle,dbos]` |
   | Lake | `phlo[defaults]` | `phlo[lake,dbos]` |

3. In `phlo.yaml`, set the orchestrator. Leave out the `services:` part on a puddle:

   ```yaml
   env:
     PHLO_ORCHESTRATOR: dbos
   services:
     dbos-worker:
       enabled: true
   ```

4. Install the packages. On a lake, start the services again:

   ```bash
   uv sync
   uv run phlo services init --force
   uv run phlo services start
   ```

5. Load the record:

   ```bash
   uv run phlo migrate history load
   ```

Do step 5 before you load anything. Otherwise every day looks missing, and loading a day again with `merge_strategy="append"` adds its rows a second time.

Your tables stay where they are. Dagster's list of old runs does not move. The same two `history` commands take a project back to Dagster, or to Airflow.

## Limits

- Write-audit-publish and `approve=` need a lake. On a puddle or a pond, a project with `wap.enabled` refuses to run.
- A new puddle has no Observatory. Use `phlo status` and `phlo logs`, or [add it](run-a-puddle-or-pond.md#add-observatory-to-a-puddle).
- The first start on a pond or a lake takes longer, because the worker's Docker image is built on your machine until `phlo-dbos` is released.
