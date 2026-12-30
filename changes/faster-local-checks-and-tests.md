### Added
- development: add `make fast`, `make check-no-test`, and `make test-lf` targets for fast inner-loop checks

### Changed
- development: run `Makefile` checks directly from `.venv/bin` and `node_modules/.bin` with `uv`/`npm` fallbacks, after one `uv sync --locked` that updates `.venv` and refuses an out-of-date `uv.lock`, parallelize `check-example-locks`, enable ESLint `--cache`, Prettier `--cache`, and TypeScript `incremental: true`, and upgrade `scripts/run-parallel` with CPU-scaled concurrency, event-driven PTY I/O, and per-task timings
- development: prune `node_modules` from `os.walk` scans in `validate_support_manifest.py`, `check_import_cycles.py`, `check_version_drift.py`, `generate_reference_docs.py`, `test_phlo_env_reads.py`, and `test_service_file_package_data.py`, and add local mtime+size caches (disabled on CI and with `--no-cache`) plus parallel builders where safe
- tests: make `conftest.py` startup and SQLite connection tracking lazy, session-scope static env and DNS fixtures, schedule slow files first under xdist, add `--jobs` parallelism to `check_changed.py`, parallelize `test_package_extra_artifacts.py`, reuse session-scoped DuckDB fixture templates, and switch Observatory Vitest to `pool: 'threads'`

### Fixed
- tests: pass `--no-experimental-webstorage` to Observatory Vitest workers so Node 26's stub `localStorage` does not break `jsdom` tests
