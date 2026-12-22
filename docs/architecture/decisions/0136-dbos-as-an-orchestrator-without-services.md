# ADR 0136: DBOS as an orchestrator without services

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0041](0041-capability-primitives-and-orchestrator-adapters.md) (orchestrator adapters), [ADR 0089](0089-local-stack-ducklake-duckdb.md) (DuckLake local stack) and [ADR 0123](0123-airflow-as-a-second-orchestrator.md) (a second orchestrator).

## Context

The DuckLake stack keeps tables on disk and queries them in-process, yet a project on it still needed Docker, for Dagster and Dagster's Postgres. Dagster and Airflow are both heavy for a project one machine can run.

Three ways to run the same three assets were measured in a fresh project without Docker, on four cores:

| | Added install | One run | Idle scheduler | After `kill -9` in a run |
| --- | --- | --- | --- | --- |
| Dagster (`dagster` CLI, `dagster dev`) | 124 MB, 36 packages | 9.0 s | 813 MB | Run stays "started" |
| Dagu (Go binary, one process per asset) | 190 MB binary | 9 s | 157 MB | Failed after about two minutes; a retry runs the failed step only |
| DBOS (Python library, in-process) | 33 MB, 5 packages | 5 s | 235 MB | Carries on from the last finished step |

Importing phlo and the project takes about two seconds per process, so an external scheduler that starts a process per asset spends most of a small run on imports. DBOS is a library: it checkpoints functions in a database and has no server.

## Decision

1. **`phlo-dbos` is an orchestrator adapter that names no service.** `exec_service_name()` is `None`. Core reads that as "assets run on this machine" (`phlo.orchestrators.selection.runs_in_container`), and `phlo init`, `phlo doctor`, `phlo logs`, `phlo dbt` and the service health alert follow it. None of them names DBOS.
2. **One launch is one process and one DBOS executor.** `phlo materialize` records a plan as JSON and runs it. The executor id and application version are the launch id, so DBOS recovers a launch exactly when a process starts that launch again, and never otherwise. A changed project does not orphan old launches, which is what happens with DBOS's default version, a hash of the code.
3. **One workflow per launch, one child workflow per unit.** A unit is an asset, or a provider group that must run together. All units of a run start at once and wait for those upstream of them. Building the unit and each of its checks are DBOS steps.
4. **Locks say who is alive.** A launch's process holds a lock for as long as it lives: a file lock with SQLite, a session advisory lock on Postgres. A free lock on an unfinished launch means it was interrupted. There is no heartbeat or stale-run timeout to tune. The same kind of lock keeps two launches from writing one asset at once. A process that loses its Postgres session stops at once, since another may take over its work.
5. **phlo keeps its own tables beside DBOS's.** Launches, runs, what each run did to each asset, and cursors for schedules, watches and alerts. On Postgres they are in a schema per project. phlo never reads DBOS's internal tables to answer a question.
6. **Project code runs on a thread that can be stopped.** A time limit or Ctrl-C raises an exception inside it. Ctrl-C cancels the launch. SIGTERM leaves it unfinished, to be resumed.
7. **`phlo worker` is one supervisor, one scheduler process and one process per launch.** The scheduler process holds the imported project and is replaced when a file changes. Launch ids of schedules and watches come from what caused them (the slot, the change), so a crash between starting a launch and noting it cannot start it twice. phlo has its own cron loop because DBOS's scheduler ties schedules to workflows registered at import.
8. **What adapters share moved to core.** Selections, partition windows, result summaries, freshness and retention jobs are in `phlo.orchestrators`, used by Airflow and DBOS.
9. **Refuse what is not there.** Write-Audit-Publish and `approve=` are refused with the setting to change, and so is the lakehouse stack in `phlo init`.

## Alternatives

- **Dagu or another Go or Rust scheduler.** Light when idle, but it runs shell commands: a process and an import per asset, a second place for run state, and no resume within an asset's checks.
- **An orchestrator of our own.** Checkpoints, recovery and replay are the hard part, and DBOS has them.
- **DBOS queues and one long-lived executor.** All launches would share one process, so a workflow that runs out of memory would end them all, and new code would need a restart of everything.
- **Dagster without Docker.** Works, with the weight above, a daemon and runs that stay "started" after a crash.

## Consequences

- A DuckLake project needs Python and nothing else.
- Assets of a launch share a process, so one that exhausts memory ends its launch. The launch can be resumed.
- Work that is interrupted in the middle of an asset is done again, as with a retry. Table writes are commits, so readers see the old or the new table.
- DBOS describes SQLite as meant for development. phlo uses it for one machine; the guide points to Postgres for several.
- DBOS's own web console is a hosted service and is not used. The Observatory does not show DBOS runs yet.
