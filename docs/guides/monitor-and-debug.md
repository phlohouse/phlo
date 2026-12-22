# Monitor and debug

Find out what is wrong with a project: which run failed, what it was doing, and whether your code, your data or a service caused it.

In a hurry? `phlo why last-failed` names the cause of the most recent failure and the command to run next.

## Before you start

- You have a project whose stack has been started, and a terminal open in its folder.

## 1. Check project and service health

Start with the diagnostic commands before reading individual logs:

```bash
uv run phlo doctor
uv run phlo status
uv run phlo services status
```

`doctor` checks your machine, the project and the running services, and prints a fix under each problem. `status` lists every asset with its last run and how fresh it is. `services status` lists the containers, their health and their ports. A healthy project ends `doctor` with `0 warnings, 0 failures`.

## 2. See what is happening and what is unusual

`phlo logs` with nothing else answers two questions: what is running now, and what is not as it normally is.

```bash
uv run phlo logs
```

```text
NOW
  ▶ dlt_events · partition 2026-12-10 · write · 31.0s so far (usually 1.0s to 1.2s)  run ff0ef1d8

UNUSUAL · last hour
  14:53:41  new        dagster-daemon      code server: no heartbeat in 20 seconds, shutting down
  14:52:10  changed    dlt_events > extract  rows 1,204 (usually 90 to 110)  phlo logs --run ff0ef1d8 --diff
  14:41:07  failed     dlt_orders          failed: ConnectionError: connection refused  phlo why dlt_orders
  14:40:58  down       nessie              was killed (exit 137) and came back

QUIET  minio · postgres · trino: nothing unusual in 3,112 lines
```

| Kind | Meaning |
| --- | --- |
| `failed` | A run failed. The line ends with the `phlo why` command that explains it. |
| `changed` | A number is outside the range it had in earlier good runs of the same step, or a service is writing far more than it usually does. |
| `new` | A service wrote a kind of line it has never written before. |
| `stopped` | Something regular has gone missing: a line a service wrote at steady intervals, or an asset that ran on a steady schedule. |
| `down`, `restarted`, `unhealthy` | What a service's container did. |
| `silent` | A run stopped reporting in the middle of a stage and gave no result. |

Nothing here is a list of patterns. Normal for a run is what earlier good runs of the same step did; normal for a service is what it wrote before. That takes history: a number is called changed after three good runs, and a service's lines are judged after it has been watched for an hour (for the first day, only lines that read as warnings or errors are called new). Services still being learned are listed under `LEARNING`.

Not reported: a container that ran and exited cleanly, and a service you stopped or restarted with `phlo services stop` or `phlo services restart`.

| Option | Effect |
| --- | --- |
| `--since 6h` | Look further back than the last hour (`10m`, `2h`, `1d`). |
| `--follow` | Keep going: print every run's stages and your own log lines as they happen, and each new unusual thing once. |
| `--json` | Emit the view as JSON. |

## 3. Read the run

Every run is recorded in the project, and `phlo logs` reads it back as a tree:

```bash
uv run phlo logs --runs
uv run phlo logs --run last-failed
uv run phlo logs --run 4e09d3ba --attempt 1
```

`--run` takes a run id, the start of one, `last` or `last-failed`. The tree shows each step, every attempt at it, the stages inside the attempt, and under each stage the log lines, queries and commits that happened there. A failed run ends with its cause: the error, the stage it happened in, the line of your code that raised it, whether every attempt failed the same way, and which stages never ran.

```text
run e65fc400  failed  after 1m 46s  partition 2026-12-09  started 15:17:12

dlt_events
├─ attempt 1 of 2  failed  359ms  15:17:12
└─ attempt 2 of 2  failed  272ms  15:17:47
   └─ extract  failed  3ms
      ├─ info  about to call the vendor API for 2026-12-09
      ├─ warn  vendor API answered slowly (4.2s)
      └─ error ConnectionError: vendor API refused the connection: HTTP 503

Cause  ConnectionError: vendor API refused the connection: HTTP 503
       raised at workflows/ingestion/events.py:22 in events during extract
       the same error on all 2 attempts
       did not run: validate, write
```

`phlo materialize` prints the same lines while the run is going, and the tree when it fails.

Your own output is part of the run. Inside an asset, `phlo.log("fetched page", page=3)`, your module's `logging` calls from INFO up, and `print` all appear under the stage that wrote them. Add `--verbose` for phlo's bookkeeping events and library logs, `--level` to choose the lowest level of your own lines, and `--json` for the tree as data.

The run journal lives in `.phlo/runs` and is kept for 14 days (`PHLO_RUN_JOURNAL_DAYS`). It needs no extra service. Set `PHLO_RUN_JOURNAL=false` in `.phlo/.env.local` to turn it off.

### Read the debug detail of a failed run

You do not need to run a failed step again with debug logging switched on. While a step runs, phlo holds its debug-level log lines (phlo's own and your project's) in memory. A step that succeeds throws them away; a step that fails writes them to the run. The tree says so on its last line:

```text
6 lines of debug detail were kept because the run failed: phlo logs --run f545206d --verbose
```

```bash
uv run phlo logs --run last-failed --verbose
```

```text
dlt_nightly_events  failed  1.5s
├─ debug nessie_resource_initialized  base_url=http://nessie:19120 explicit_base_url=False
├─ debug capability_resolved  capability_type=table_store capability_name=iceberg
├─ extract  1,200 rows  ok  423ms
```

Each line sits under the stage it was written in, with its original time. `--level debug` shows them without the rest of `--verbose`. Successful runs stay as short as before, and nothing extra is printed to the console or written to log files. Third-party libraries keep their own log level. The newest 2,000 lines per step are held. Set `PHLO_RUN_KEEP_DEBUG=false` in `.phlo/.env.local` to turn this off.

### Ask why

`phlo why` answers for an asset (its most recent run) or a run:

```bash
uv run phlo why dlt_events
uv run phlo why last-failed
```

```text
dlt_events has failed since 2026-12-10 02:00 (1 attempt in the last run, 1 run).

  Cause     PanderaContractValidationError: Pandera contract validation failed: 171 of 1,200 rows failed
            during validate
  Probably  dlt_events > extract: rows 1,200, usually 96 to 104
            warned for the first time: "vendor payload is Nx its usual size"
  Effect    dlt_events: no table commit was recorded in this run
            raw.events was last committed by run a1fbd5bd

  Cause is the error the run recorded. Probably is a guess from what changed.

  Next      phlo logs --run 0f67cf3f         the full run
            phlo logs --run 0f67cf3f --diff  against the last good run
            phlo materialize dlt_events      try again
```

**Cause** is what the run recorded. **Probably** is a guess and is labelled as one: the numbers furthest from what earlier good runs had, and warnings that had not been seen before. With no earlier good run there is nothing to compare, and `phlo why` says so and makes no guess.

### Compare with the last good run

```bash
uv run phlo logs --run last-failed --diff
```

```text
run 0f67cf3f against run a1fbd5bd  started 2026-12-09 02:00:04  succeeded in 7.5s
numbers are judged against the last 3 good runs

  changed   dlt_events > validate: failed, was ok
            dlt_events > extract: rows 1,200, usually 96 to 104
  new       "vendor payload is Nx its usual size"
  missing   dlt_events > write
```

The run is compared with the last successful run of the same steps. A number is listed as changed only when it is well outside the range of up to ten earlier good runs. `new` holds work and messages that no earlier good run had; `missing` holds work the last good run did and this one did not. Both commands take `--json`.

### See how recent runs went

To see whether one failure is part of a pattern, look at the totals:

```bash
uv run phlo metrics summary
uv run phlo metrics asset dlt_events
```

`summary` counts the project's recent runs, how many failed, how long they took and how much they wrote. `asset` lists the recent runs of one asset. Both read the records Phlo keeps of each run, so no service has to be running. A number that no run recorded shows as "not recorded".

### See what the services did during the run

A run's own events cannot say that its container was killed for memory, or that the catalogue went away halfway through. `phlo logs --run` adds what the containers did while the run was going:

```text
run 01dee0d7  failed  after 3m 33s  partition 2026-12-10  started 02:00:41

dlt_events
├─ attempt 1 of 4  failed  26.3s  02:00:41
...
└─ attempt 4 of 4  failed  26.3s  02:03:48
   ├─ extract  50 rows  ok  25.3s
   └─ write  merge into raw.events  failed  108ms
      └─ error ConnectionError: ... Connection refused

services during this run
├─ nessie  was killed (signal 9, exit code 137)  02:01:01  during dlt_events > extract  and did not come back
│  its last lines before that:
│    2026-12-10 02:00:57,836 INFO  [io.quarkus.http.access-log] ... "GET /api/v1/config HTTP/1.1" 200 62
└─ 13 others had nothing to report

Cause  ConnectionError: ... Connection refused
       during write
       the same error on all 4 attempts
```

A service is listed when its container exited, was killed, ran out of memory, restarted or turned unhealthy, when it was already down as the run began, or when it wrote lines that read as warnings or errors in the run's time window. `phlo why` puts a service that went down under **Probably**, and under **Not** when it was just as down in the last good run, or when the error is not about it: data that breaks a contract is never blamed on a service that happened to restart meanwhile.

When the container the run itself was in runs out of memory, the run cannot report anything. The services can, and that becomes the cause:

```text
run 4598ec1b  failed  partition 2026-12-10  started 02:53:16

services during this run
├─ dagster  ran out of memory (limit 4 GB)  4 times, 02:53:21 to 02:55:25  (this run was running in it)
└─ 13 others had nothing to report

Cause  OutOfMemory: the dagster container, which was running this run, ran out of memory (limit 4 GB)
       4 times in this run
       last heard from the run: "building the vendor payload in memory"
```

Raise the limit with `services.<name>.memory` in `phlo.yaml` (see [the configuration reference](../reference/configuration.md)), or make the step hold less in memory at once.

Container runtimes forget their events within minutes, so while services are up a small background process on the host records them to `.phlo/runs`. `phlo services start`, `phlo materialize`, `phlo logs --run` and `phlo why` start it when it is not running, and it stops by itself once the project has no containers. A run says "nothing to report" only when it was watched from start to end; otherwise it says what is not known. To turn the recorder off:

```yaml
infrastructure:
  record_service_events: false
```

Dagster at `http://localhost:10006` shows the same runs with its own step logs and asset checks.

## 4. Read the raw service output

When the question is about a service rather than a run, read what the containers wrote:

```bash
uv run phlo logs --all --lines 100 --timestamps
uv run phlo logs --all trino --since 10m
```

Naming a service, or passing any of the options below except `--since` and `--follow`, also gives raw output, as does `phlo services logs`.

| Option | Effect |
| --- | --- |
| `--lines N` | Limit the number of log lines. |
| `--since VALUE` | Show entries after a relative or absolute time. |
| `--until VALUE` | Stop at a time boundary. |
| `--timestamps` | Include timestamps in the output. |
| `--follow` | Keep printing new lines. |
| `--backend NAME` | Select the container backend (`docker`, `podman`). |

## 5. Look at the table and what it feeds

Check whether the table changed, and which assets read it:

```bash
uv run phlo tables history raw.events
uv run phlo trino query "SELECT count(*) FROM iceberg.raw.events"
uv run phlo lineage inspect dlt_events --direction downstream
```

`phlo tables history` lists every commit to the table with its time, so a run that failed before its write left nothing there.

`phlo lineage` needs one more package: `uv add phlo-lineage`, then `phlo services restart`. It records what each run reads and writes from then on, so an asset appears after its next run.

## 6. Reproduce one partition

Run the failed asset again for its exact partition:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

The run prints each stage as it happens, and the full tree if it fails. A run that works ends with `Successfully materialized dlt_events`. [Recover a failed run](recover-a-failed-run.md) covers when it is safe to repeat a run, and how to repeat many days.

## 7. Look in the browser

Observatory shows the same runs, plus asset health, table previews and quality results. Add it once:

```bash
uv run phlo services add observatory
```

Then open `http://localhost:3001`. Dagster at `http://localhost:10006` shows the steps, schedules and asset checks. `phlo services ports` lists the address of everything that is running.

## Common problems

| You see | Do this |
| --- | --- |
| A service is `unhealthy` or keeps restarting | `phlo logs --all <service> --lines 50`, then `phlo services restart --service <service>`. |
| A partition is refused | Use `--partition YYYY-MM-DD`, with a date the asset covers. Leave it out for an asset that has no partitions. |
| Validation failed | `phlo why` names the column and the rule. Fix the data or [the rule](add-quality-checks.md). |
| `Catalog ... not found` in a query | Name the catalog: `iceberg.raw.events`, not `raw.events`. |
| Your code change has no effect | `phlo services restart --service dagster-code`. |
| A new asset does not appear | `phlo doctor`, then `phlo logs --all dagster-code --lines 50` for an import error. |

## Related

- [Recover a failed run](recover-a-failed-run.md).
- [Send alerts](send-alerts.md) to hear about a failure without looking.
- [Test a project](test-a-project.md) for repeatable workflow checks.
- [Add quality checks](add-quality-checks.md) for validation failures.
- [Evidence, audit, and compliance](../concepts/evidence-audit-and-compliance.md) for run records and evidence packs.
- [Add observability](add-observability.md) for telemetry, logs, metrics, and alerts.
