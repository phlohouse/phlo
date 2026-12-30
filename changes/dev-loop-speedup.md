### Added
- development: add `make fast`, `make check-no-test`, `make test-lf`, and `make test-impact` (AST reverse-dependency test selector) for sub-second inner-loop checks
- development: add local mtime+size fingerprint caches (disabled on CI and with `--no-cache`) for Observatory checks, reference doc verification, import contracts, vocabulary checks, and Markdown link parsing

### Changed
- development: enable Ruff `TC001`–`TC005` (with `[tool.ruff.lint.flake8-type-checking]` runtime-evaluated base classes and decorators), `PLE`, `ISC002`/`ISC003`, `RUF006`/`RUF015`/`RUF019`/`RUF100`, `PERF102`, `FURB`, and blocking-call `ASYNC2xx` rules across the workspace
- phlo: convert 34 workspace package roots to PEP 562 lazy `__getattr__` exports, defer heavy CLI and provider plugin imports, replace `copy.deepcopy` in service manifest cloning with a YAML-safe clone, and avoid redundant project env reads during orchestrator selection
- development: upgrade `scripts/run-parallel` with CPU-scaled concurrency, event-driven PTY I/O, and per-task timing; run `Makefile` checks directly from `.venv/bin` and `node_modules/.bin`, parallelize `check-example-locks`, and prune `node_modules` from tooling `os.walk` scans
- tests: make `conftest.py` startup and SQLite connection tracking lazy, session-scope static env and DNS fixtures, skip importing `tests/integration/` under default `-m 'not integration'`, tighten `check_changed.py` repo-scan matching, parallelize `test_package_extra_artifacts.py`, and switch Observatory Vitest to `pool: 'threads'`

### Fixed
- tests: pass `--no-experimental-webstorage` to Observatory Vitest workers so Node 26's stub `localStorage` does not break `jsdom` tests
