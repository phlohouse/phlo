### Fixed

- `phlo logs --run` lost the end of a step (its write, checks and outcome) when the step ran in a worker process and the machine was busy. Worker processes end without running `atexit` handlers, so run-journal events still queued for delivery were dropped; on Python 3.12, a worker that exited right after its last event lost all of them. Workers now deliver queued events before they exit.
- A run's journal-only records (such as its outcome) were dropped in a process that had not logged anything before them. The journal now sets telemetry up on first use.
