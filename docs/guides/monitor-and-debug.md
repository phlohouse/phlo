# Monitor and debug

This guide uses Phlo's health, status, log, lineage, and metrics commands to narrow a failed run to a service, partition, validation, or catalog problem.

## Before you start

- You have a project with `.phlo/` initialised and permission to read service logs.
- The local stack is running, or you have the deployment's Phlo CLI context.
- You know the asset and partition that failed.

## 1. Check project and service health

Start with the diagnostic commands before reading individual logs:

```bash
phlo doctor
phlo status
phlo services status
```

`doctor` summarises environment and live checks, `status` reports assets and runs, and `services status` prints Docker service names, health, and ports. A healthy tutorial stack reports `Summary: 14 ok, 0 warnings, 0 failures, 0 skipped`.

## 2. See what is happening and what is unusual

`phlo logs` with nothing else answers two questions: what is running now, and what is not as it normally is.

```bash
phlo logs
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
phlo logs --runs
phlo logs --run last-failed
phlo logs --run 4e09d3ba --attempt 1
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
phlo logs --run last-failed --verbose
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
phlo why dlt_events
phlo why last-failed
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
phlo logs --run last-failed --diff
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

A service is listed when its container exited, was killed, ran out of memory, restarted or turned unhealthy, when it was already down as the run began, or when it wrote lines that read as warnings or errors in the run's time window. `phlo why` puts a service that went down under **Probably**, and under **Not** when it was just as down in the last good run.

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
phlo logs --all --lines 100 --timestamps
phlo logs --all trino --since 10m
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

## 5. Inspect lineage, metrics, and the catalog

Use metadata commands to establish whether the failure occurred before or after a table commit:

```bash
phlo lineage inspect dlt_events
phlo metrics summary
phlo tables list
phlo tables history raw.events
```

`phlo lineage` comes from the `phlo-lineage` package, which `phlo[defaults]` does not include: add it with `uv add phlo-lineage`. Lineage shows upstream and downstream assets, metrics summarises platform measurements, and catalog history proves whether a successful snapshot was committed.

## 6. Reproduce one partition

Materialise the failed asset with its exact partition instead of selecting every asset:

```bash
phlo materialize dlt_events --partition 2025-01-15
```

The streamed log identifies the first failing step. A successful retry ends with `Successfully materialized dlt_events` and adds a catalog snapshot.

## 7. Open Observatory when enabled

Observatory is the optional browser surface for asset health, lineage, table previews, quality evidence, and service status. Enable it and regenerate the stack:

```yaml
infrastructure:
  services:
    observatory:
      enabled: true
```

```bash
phlo services init
phlo services start --service observatory
```

The UI is exposed on port `3001` when the package's default mapping is used. `phlo services ports` is authoritative for a customised deployment.

| Failure | First check | Fix |
| --- | --- | --- |
| Service unhealthy | `phlo services status` and service logs. | Restart the named service, then inspect its dependency and port mapping. |
| Partition rejected | Materialisation output and partition format. | Use `--partition YYYY-MM-DD` and confirm the asset declares compatible partitions. |
| Validation failure | Dagster asset checks and validation log. | Correct the source rows or schema constraint before retrying. |
| Catalog not found | `phlo tables list` and Nessie/Trino logs. | Start the catalog services and use `phlo trino --catalog iceberg`. |

## Verify

```bash
phlo doctor
phlo metrics summary
```

The diagnostic summary has no failures, and metrics returns a response rather than an unavailable-backend message.

## Related

- [Test a project](test-a-project.md) for repeatable workflow checks.
- [Add quality checks](add-quality-checks.md) for validation failures.
- [Expose data](expose-data.md) for Observatory and API surfaces.
- [Evidence, audit, and compliance](../concepts/evidence-audit-and-compliance.md) for run records and evidence packs.
- [Add observability](add-observability.md) for telemetry, logs, metrics, and alerts.
