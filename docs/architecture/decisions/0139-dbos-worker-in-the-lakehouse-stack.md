# ADR 0139: The DBOS worker as a service of the lakehouse stack

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- The lakehouse stack is called `lake` since [ADR 0140](0140-puddle-pond-and-lake.md).
- Builds on [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) (DBOS as an orchestrator; this replaces its point 9), [ADR 0124](0124-write-audit-publish-on-airflow.md) (one Write-Audit-Publish core, a run store per orchestrator) and [ADR 0127](0127-observatory-on-any-orchestrator.md) (the Observatory reads any orchestrator).

## Context

DBOS ran only projects whose data is on the same machine. An Iceberg project's catalogue, query engine and object store are reached by their names inside the stack, so its assets have to run there. Such a project had to take Dagster or Airflow, and with them Write-Audit-Publish, approvals and the Observatory, none of which DBOS had.

## Decision

1. **One service, `dbos-worker`, runs `phlo worker`.** `services.dbos-worker.enabled` in `phlo.yaml` is what decides where a project's assets run. `phlo init --orchestrator dbos --stack lakehouse` writes it. With it, `phlo materialize` and `phlo status` run in the container; without it, on this machine, as before.
2. **The run database is the interface to the Observatory.** The API reads phlo's own tables, and the worker keeps a description of the project beside them, so the API never imports project code. The API writes there too: a launch to start, a launch to cancel, a schedule to pause. The worker does the work.
3. **One launch is one staged run.** All its partitions go to one staging ref and are published as one commit. The runs of a launch carry its id (`OrchestratorRun.launch_run_id`), which is what the sealed launch report names. Airflow batches use the same field.
4. **The process that runs a launch also stages and publishes it.** It waits its turn, prepares and seals the ref, runs the assets, judges the result and publishes. There is no sensor to wait for. Judging and publishing use the shared code, under a lock, so only one process publishes at a time.
5. **The worker covers what no process is there for.** It publishes launches approved later or whose process died, starts what the Observatory queued, and removes old staging refs.
6. **A crash changes nothing about the staged run.** The launch keeps its ref in its recorded plan. If it died before that was written, the sealed report still names the ref and the launch takes it up again.

## Alternatives

- **Reach the lakehouse from the host.** Works for queries. Iceberg hands out file locations on the object store's address inside the stack, so writes fail.
- **An HTTP API in the worker for the Observatory.** A port, credentials and a second thing that can be down, for what two processes on one database already share.
- **A sensor that publishes, as on Dagster and Airflow.** Adds up to a minute, and a run is published only while the worker is up.

## Consequences

- A lakehouse stack can replace Dagster's three containers with one.
- `phlo materialize` ends with the data published, or says why it is not.
- Under Write-Audit-Publish a failed run is started again as a new launch; the Observatory refuses to retry part of it.
- DuckLake has no refs, so `wap.enabled` is refused there with the reason.
