# ADR 0137: Load history moves between orchestrators as files in the project

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- Applies to `phlo.capabilities.load_history`, `phlo migrate history`, `phlo.run_evidence.transfer`, `phlo-dagster` and `phlo-airflow`.

## Context

`phlo migrate tables` moves a project's rows to another table store. The record of which assets and partitions are loaded does not move with them, because each orchestrator keeps its own: Dagster on a developer's machine, Dagster in Docker and Airflow all start empty. In a real move the new stack showed every loaded day as missing, and loading one again doubled the rows of a table that appends.

Phlo's run evidence cannot stand in for that record. It describes runs, many of which end without a final status, and it is itself in SQLite on a machine and in PostgreSQL in a stack.

## Decision

1. **The orchestrator's own record is the source.** An adapter may implement `LoadHistory`: `list_loads()` returns the newest write of every asset and partition, `accept_loads()` records loads as done and returns how many were new. No orchestrator is named in core, and an adapter without it is refused with a clear message.
2. **A load counts once its data was written.** A check that failed afterwards does not undo that: the rows are in the table. An asset that itself reported failure, and a staged batch that was never published, are not loads.
3. **Accepting starts nothing and keeps the time.** Dagster gets runless materializations and Airflow gets asset events in its own tables, both at the time of the original write and naming the original run. Freshness therefore counts from the real load. Dagster's and Airflow's public calls stamp the current time, and Airflow's API also queues dependent DAGs, so neither is used.
4. **The history travels as files.** The old and new records are usually out of reach of one process: one is on the host, the other in a container. `phlo migrate history save` writes `.phlo/state/history/`, which both sides mount, and `load` reads it. By default each runs in the orchestrator's container; `--local` is for an orchestrator on this machine.
5. **Run evidence is copied as rows.** Both stores have the same tables at the same schema version, so checksums, times and identities stay what they were, and a replayed hook is still recognised.
6. **What the target has wins.** Saving, loading twice, or loading after the new stack already ran, never replaces a record.

## Consequences

- A moved project shows the days it has loaded, and a backfill of missing days loads only missing ones.
- The old orchestrator's list of runs and their logs stays behind. `phlo logs` keeps its runs, which are files in the project.
- An adapter for another orchestrator needs two methods to take part.

## Alternatives considered

- **Rebuild the record from run evidence.** Rejected: runs without a final status would be guessed at.
- **Rebuild it from partition columns in the tables.** Rejected: a day without rows, an unpartitioned table and a rewritten model cannot be told from a day never loaded.
- **Copy the orchestrator's database.** Rejected: it works only between two installations of the same orchestrator, and ties the move to its internal schema.
