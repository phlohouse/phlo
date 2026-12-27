### Added
- phlo-mcp: tools that explain a failed run, group failures by cause, and read environments, jobs, schedules, loads, checked runs, branches, incidents, table history and access, and SQL models

### Changed
- phlo-mcp: `get_run_logs` and `render_run_trace_tree` need `env` and read the run's own log, so they work without a log store. `get_run_logs` returns numbered lines in `items`, takes `problems`, `info` or `debug` as `level`, and pages with `after` and `before` instead of `cursor`
- phlo-mcp: `list_partitions` returns the API's answer in `payload`, as the other tools do

### Removed
- phlo-mcp: `search_run_logs`, `follow_run_logs` and `get_run_status`; use `get_run_logs` and `get_run`

### Fixed
- phlo-mcp: a refused environment points at `list_environments` instead of only saying "access denied"
- phlo: `phlo services add phlo-api` on a puddle gives an API that answers, also without Observatory
- phlo-api: a refused workflow, held-run decision, branch change or rollback no longer blocks the next attempt
- phlo-api: branch changes on a stack without branches are refused with the reason; a pond created branches that held nothing
- phlo-api: when a backend fails, the API's log says what it answered
