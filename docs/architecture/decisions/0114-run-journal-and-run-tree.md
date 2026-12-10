# ADR 0114: A run journal, and logs read as a run tree

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0096](0096-bounded-service-logs-and-memory.md) (service output is kept, bounded, where the container wrote it) and on the canonical events phlo already emits through phlo-observe.

## Context

`phlo logs` printed the raw output of every container, interleaved. That is exhaustive and is still needed, but it does not answer the question people open it with: what did my run do, and why did it fail? The answer was spread over three places (the orchestrator's event log, service output, and an observer or log store that a fresh project does not run), and `phlo materialize` printed only "materialization failed" with a pointer to a service log that never sees a one-off command's output.

Phlo already describes a run as events with coordinates: an operation has a span and names the span it ran inside; a log line carries the span it was written in. Queries and commits are emitted as operations by the engines that run them. The pieces of a tree were there. What was missing was somewhere to read them from that every project has, a few more coordinates (stages, attempts, the project's own log lines), and a reader.

## Decision

1. **Every project keeps a run journal.** The processes that execute runs append their canonical events to `.phlo/runs/journal/<day>/<session>-<host>-<pid>.jsonl`, one event per line. It is a drain on the existing telemetry runtime, so it holds exactly what an observer would be sent and adds no second event model. It needs no service, store or credential; nothing leaves the project. Orchestrator services ask for it with `PHLO_RUN_JOURNAL` (default `true`; set `false` in `.phlo/.env.local` to turn it off). Whole days are deleted after `PHLO_RUN_JOURNAL_DAYS` (default 14). A journal that cannot be written is skipped: recording never fails the work.
2. **A run is read as a tree.** `phlo.runs.tree` builds, from one run's events, its steps, every attempt at each step, the stages inside an attempt, and under each stage the log lines, queries and commits that happened there. Core names no engine: anything that emits an operation inside a stage is filed under it. The tree also derives the cause of a failure: the error, the stage it happened in, the line of project code that raised it, whether every attempt failed the same way, and which planned stages never ran.
3. **Stages are declared by the code that runs them.** `phlo.telemetry.stage(name)` wraps one stage of a step. The dlt ingester declares extract, validate and write; other providers add theirs the same way.
4. **The project's own output joins the run.** Inside a step, `phlo.log()`, records from the project's own `logging` loggers (INFO and up) and `print` output become events under the stage that wrote them. Phlo's and libraries' loggers keep the configured level. Nothing is taken away from the console or the orchestrator's capture.
5. **Work phlo starts elsewhere is stamped.** `phlo.telemetry.work_stamp()` names the run and step in flight. Each engine attaches it in its own form: Trino queries carry it as client tags, Iceberg snapshots as snapshot properties. A table's history and an engine's query list can then be read by run without a lookup, and a service that reports back can be filed under the step that asked.
6. **The terminal reads the journal.** `phlo logs --run <id|prefix|last|last-failed>` prints the tree and `phlo logs --runs` lists recent runs; neither needs a container backend. `phlo materialize` shows each stage, warning and line of project output as it happens, and on failure prints the tree and its cause. `phlo logs --all` is the raw service output, unchanged.
7. **A run is compared with the good runs before it.** `phlo.runs.diff` reduces a run to facts: each piece of work in the last attempt at a step, with its outcome and its numbers (duration, rows, bytes), and the warnings and errors it logged with ids and numbers removed. `phlo logs --run <id> --diff` compares those with the last successful run of the same steps and reports what is the same, changed, new and missing. A number counts as changed only when it falls outside the range of up to ten earlier good runs by a margin, so one unusual run does not define normal. Core reads no engine-specific field: any numeric attribute of an event is a measure.
8. **`phlo why` separates what was recorded from what is inferred.** For an asset or a run it gives the cause (the recorded error, where it was raised, whether every attempt failed the same way), then guesses under their own label (the numbers furthest from normal and warnings seen for the first time), then the effect (whether a table commit was recorded, and which run last committed), then what to run next. It states nothing the journal does not hold; with no earlier good run it makes no guess and says so.
9. **A step retried inside a run is an attempt.** The orchestrator adapter reports the step's retry count as the attempt unless the run names one, so each retry has its own evidence.

## Consequences

- A fresh `phlo init` project gets the run tree with no extra service or setting.
- The journal is per project and per machine. Shared history, comparison across many runs and alerting remain the observer's job; it receives the same events, so the same tree can be built there.
- Notices about how a project is set up (for example that sign-in is off) are marked as standing and left out of run views unless `--verbose` is given; they are still logged.
- Runs launched by something other than the orchestrator services are journaled only when that process sets `PHLO_RUN_JOURNAL`.

## Alternatives considered

- **Require the observer service.** It already stores these events, but it needs Postgres and a container, which a DuckLake project does not have, and a fresh project would have no run view until it was added.
- **Read the orchestrator's event log.** It knows steps but not what happened inside them, and it would tie the view to one orchestrator.
- **Parse container output.** It is unstructured and cannot be tied to a run or a stage.
