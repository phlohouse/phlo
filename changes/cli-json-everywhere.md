### Added
- phlo: every command takes `--json`, before or after the command. A command with a structured result prints it; any other returns what it printed as `data.output`, child processes included. Commands that stream or are interactive (`dev`, `monitor`, `mcp serve`) refuse it with `json_not_supported` before running
- phlo: with `--json`, nothing is written to stderr on success (what a command wrote there becomes `warnings`), and a failure is one error line on stderr with an empty stdout
- phlo: `--json` results for `alerts test|list|status`, `tables inspect`, `branch create|delete`, `lineage inspect|impact|status` and `duckdb tables`

### Changed
- phlo: `--format json` is gone from `branch list|diff`, `tables list|history`, `schema list|diff`, `migrate run|status`, `migrate schema diff|plan|history`, `sling discover`, `duckdb query`, `config inspect` and `operations maintenance`; use `--json`. `operations maintenance apply --plan` accepts the saved result of `plan --json`

### Fixed
- phlo: a command that needs a credential the project never generated now says how to set it and exits 1, instead of printing a traceback (or "Unexpected command failure" with `--json`)
