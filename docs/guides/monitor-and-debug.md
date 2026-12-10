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

## 2. Read the run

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

Dagster at `http://localhost:10006` shows the same runs with its own step logs and asset checks.

## 3. Read the raw service output

When the question is about a service rather than a run, read what the containers wrote:

```bash
phlo logs --all --lines 100 --timestamps
phlo logs --all trino --since 10m
```

`--all` is optional; without `--run` or `--runs`, `phlo logs` shows service output.

| Option | Effect |
| --- | --- |
| `--lines N` | Limit the number of log lines. |
| `--since VALUE` | Show entries after a relative or absolute time. |
| `--until VALUE` | Stop at a time boundary. |
| `--timestamps` | Include timestamps in the output. |
| `--follow` | Keep printing new lines. |
| `--backend NAME` | Select the container backend (`docker`, `podman`). |

## 4. Inspect lineage, metrics, and the catalog

Use metadata commands to establish whether the failure occurred before or after a table commit:

```bash
phlo lineage show dlt_events
phlo metrics summary
phlo catalog tables
phlo catalog history raw.events
```

Lineage shows upstream and downstream assets, metrics summarises platform measurements, and catalog history proves whether a successful snapshot was committed.

## 5. Reproduce one partition

Materialise the failed asset with its exact partition instead of selecting every asset:

```bash
phlo materialize dlt_events --partition 2025-01-15
```

The streamed log identifies the first failing step. A successful retry ends with `Successfully materialized dlt_events` and adds a catalog snapshot.

## 6. Open Observatory when enabled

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
| Catalog not found | `phlo catalog tables` and Nessie/Trino logs. | Start the catalog services and use `phlo trino --catalog iceberg`. |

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
