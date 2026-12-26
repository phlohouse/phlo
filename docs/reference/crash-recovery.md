# Crash recovery

Phlo is tested every night for what happens when a service dies in the middle of a write or a publish. The test kills a service at a key point on a live stack, restarts it and checks the data. It runs the default stack, a lake (Iceberg on MinIO, Nessie, Trino, PostgreSQL and Dagster) in a fresh `phlo init` project.

The test is [`crash_recovery.py`](../../scripts/benchmarks/crash_recovery.py). It runs nightly, on demand from the **Crash recovery** workflow, and on pull requests that change it. It takes about half an hour, so it does not run on every pull request.

## What it checks

After every crash and restart:

- **No partial publish.** The table shows either everything it showed before the write or the complete new partition, never part of it, and never a key twice.
- **No lost data.** Resuming ends with exactly the partition's rows: the expected count, each key once, and the expected first and last key.
- **Clean resume.** A rerun of an ingestion completes the partition. A Write-Audit-Publish (WAP) run either finishes and publishes on its own once the stack is back, or is marked failed with nothing published, and a relaunch publishes. A publication that was interrupted completes by itself, publishes exactly the audited candidate once, and leaves the target at that candidate.

Each scenario writes a 1,000,000-row daily partition staged as five files, so a load that committed file by file would show up as a partial partition.

## Scenarios

| Scenario | Killed | When |
| --- | --- | --- |
| Ingest | Orchestrator (`dagster`) | While the load is written to the table |
| Ingest replay | Orchestrator (`dagster`) | While an already loaded partition is merged again |
| Ingest | Catalog (`nessie`) | While the load is written to the table |
| Ingest | Object store (`minio`) | While the load is written to the table |
| Ingest | Query engine (`trino`) | As the run starts |
| WAP write | Orchestrator (`dagster-code`, which runs the run) | After the audit branch receives its first commit |
| WAP write | Object store (`minio`) | After the audit branch receives its first commit |
| WAP publish | Orchestrator (`dagster-code`, which runs the promotion sensor) | The moment the sensor records its intent to publish, before it can publish |
| WAP publish | Catalog (`nessie`) | The moment the sensor records its intent to publish |
| WAP publish | Object store (`minio`) | The moment the sensor records its intent to publish |
| WAP publish | Query engine (`trino`) | The moment the sensor records its intent to publish |
| Approval | Every service, then the orchestrator | While a run waits for approval; then, after approval, as it publishes |

The approval scenario also checks that the run is still held for the same candidate after a full restart, and that the published run carries the approval in its evidence.

A crash can land slightly earlier or later than aimed. The checks hold wherever it lands, and the result records where each crash was aimed and what the table showed afterwards.

## What recovers how

- An ingestion writes its whole load in one table commit, so a crash leaves the table as it was. Run the materialization again.
- A run whose worker process dies is marked failed: Dagster's run monitoring asks the code server whether it still runs a launched run, and runs started by `phlo materialize` are failed when the webserver restarts or the next `phlo materialize` starts.
- A WAP publication records its intent before it touches the catalog. If the process dies after that, the promotion sensor settles the outcome from the catalog on its next tick: the target at the audited hash means it published, the target unchanged means it did not, and it publishes then. Only a target that someone else moved needs a person (`merge_outcome_unknown`, then `phlo wap settle`).

## Running it

```bash
uv run python scripts/benchmarks/crash_recovery.py --output result.json
uv run python scripts/benchmarks/crash_recovery.py --only "WAP publish"
```

`--only` runs the scenarios whose name contains the text. The project directory is replaced on each run and the stack is removed afterwards unless `--keep-running` is given.
