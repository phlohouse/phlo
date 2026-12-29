# Crash recovery

phlo is tested every night for what happens when a service dies while a run writes, or while it goes live. The test kills a service at a key point on a live stack, restarts it and checks the data. It runs the default stack, a lake (Iceberg on MinIO, Nessie, Trino, PostgreSQL and Dagster) in a fresh `phlo init` project.

The test is [`crash_recovery.py`](../../scripts/benchmarks/crash_recovery.py). It runs nightly, on demand from the **Crash recovery** pipeline, and on pull requests that change it. It takes about half an hour, so it does not run on every pull request.

## What it checks

After every crash and restart:

- **Never half a load.** The table shows either everything it showed before the write or the complete new partition, never part of it, and never a key twice.
- **No lost data.** Resuming ends with exactly the partition's rows: the expected count, each key once, and the expected first and last key.
- **Clean resume.** A rerun of an ingestion completes the partition. A write-audit-publish run either finishes and goes live on its own once the stack is back, or is marked failed with nothing live, and a new run goes live. A run that was interrupted while it went live completes by itself, puts exactly the checked data live once, and leaves the target at that data.

Each scenario writes a 1,000,000-row daily partition as five files, so a load that committed file by file would show up as a partial partition.

## Scenarios

| Scenario | Killed | When |
| --- | --- | --- |
| Ingest | Orchestrator (`dagster`) | While the load is written to the table |
| Ingest replay | Orchestrator (`dagster`) | While an already loaded partition is merged again |
| Ingest | Catalogue (`nessie`) | While the load is written to the table |
| Ingest | Object store (`minio`) | While the load is written to the table |
| Ingest | Query engine (`trino`) | As the run starts |
| WAP write | Orchestrator (`dagster-code`, which runs the run) | After the audit branch receives its first commit |
| WAP write | Object store (`minio`) | After the audit branch receives its first commit |
| Going live | Orchestrator (`dagster-code`, whose sensor puts runs live) | The moment the sensor records that it is about to put the run live, before it does |
| Going live | Catalogue (`nessie`) | The moment the sensor records that it is about to put the run live |
| Going live | Object store (`minio`) | The moment the sensor records that it is about to put the run live |
| Going live | Query engine (`trino`) | The moment the sensor records that it is about to put the run live |
| Approval | Every service, then the orchestrator | While a run waits for approval; then, after approval, as it goes live |

The approval scenario also checks that the run is still held for the same data after a full restart, and that the live run carries the approval in its evidence.

A crash can land slightly earlier or later than aimed. The checks hold wherever it lands, and the result records where each crash was aimed and what the table showed afterwards.

## What recovers how

- An ingestion writes its whole load in one table commit, so a crash leaves the table as it was. Run the materialization again.
- A run whose worker process dies is marked failed: Dagster's run monitoring asks the code server whether it still runs a launched run, and runs started by `phlo run` are failed when the webserver restarts or the next `phlo run` starts.
- A run that goes live records its intent before it touches the catalogue. If the process dies after that, the sensor settles the outcome from the catalogue on its next tick: the target at the audited hash means it went live, the target unchanged means it did not, and the sensor puts it live then. Only a target that someone else moved needs a person (`merge_outcome_unknown`, then `phlo wap settle`).

## Running it

```bash
uv run python scripts/benchmarks/crash_recovery.py --output result.json
uv run python scripts/benchmarks/crash_recovery.py --only "Going live"
```

`--only` runs the scenarios whose name contains the text. The project directory is replaced on each run and the stack is removed afterwards unless `--keep-running` is given.
