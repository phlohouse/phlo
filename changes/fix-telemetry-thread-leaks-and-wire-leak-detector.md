### Fixed

- Updated `phlo.telemetry.reset_for_tests()` to call bounded `shutdown(timeout=0.05)` on the active `observe-core` runtime before detaching it, preventing orphaned `observe-core-0` worker threads and shutdown flush errors across tests.
- Updated `scripts/pytest_leaks.py` to ignore Python's own `multiprocessing.resource_tracker` helper process.

### Added

- Added `make test-leaks` to run `scripts/pytest_leaks.py` over the test suite or selected `TEST_PATHS`.
