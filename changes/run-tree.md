### Added
- phlo: `phlo logs --run <id>` shows a run as a tree: each step, every attempt, the stages inside it, and the log lines, queries and commits under each stage, ending with the cause of a failure (the error, the stage, the line of your code that raised it, and what never ran). It takes a run id, the start of one, `last` or `last-failed`; `phlo logs --runs` lists recent runs
- phlo: every project keeps a run journal in `.phlo/runs` that these commands read. It needs no extra service and nothing leaves the project; set `PHLO_RUN_JOURNAL=false` to turn it off, and `PHLO_RUN_JOURNAL_DAYS` (default 14) for how long it is kept
- phlo: `phlo.log("message", key=value)` writes a line into the run you are in. Your own `logging` calls (INFO and up) and `print` output inside an asset are captured the same way
- phlo: `phlo logs --all` names the raw output of every service explicitly
- phlo-trino: queries phlo starts carry the run, step and asset as client tags, and their events record what Trino read
- phlo-iceberg: snapshots record the run, step and asset that wrote them as snapshot properties
- phlo-dlt: an ingestion reports its extract, validate and write stages

### Changed
- phlo-dagster: `phlo materialize` shows each stage, warning and line of your own output as it happens. A failed run prints its tree and cause instead of "Last output", and points at `phlo logs --run`
- phlo-dagster: `phlo materialize` with a name that matches no asset says so and suggests the asset you meant
