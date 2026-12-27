### Added

- Added `scripts/refresh_slow_files.py` to refresh `SLOW_FILES` in `scripts/ci_shard.py` directly from JUnit XML CI timing reports.
- Added `scripts/check_slow_tests.py` to flag unmarked tests exceeding the duration budget in JUnit XML reports.
- Documented property/stateful oracle rules, shared-fake contract requirements, leak detection, and shard timing refresh in `docs/contributing/testing-gates.md`.
