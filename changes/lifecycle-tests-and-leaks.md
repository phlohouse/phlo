### Added

- Added Hypothesis state machine tests that drive phlo's own code against a model: DuckLake
  tables under every schema policy, with migrations, rollback and time travel
  (`packages/phlo-ducklake/tests/test_table_history_machine.py`), DBOS launches that are stopped,
  cancelled and resumed (`packages/phlo-dbos/tests/test_launch_machine.py`), and
  Write-Audit-Publish with approvals, other writers and a catalogue whose answers get lost
  (`packages/phlo-dbos/tests/test_wap_machine.py`).

### Fixed

- Fixed a DuckDB query that was cancelled before it started leaving a thread running for as long
  as the process lived.
- Tests no longer leave log handlers, signal handlers or threads behind for the tests after them.
- pytest no longer logs to the checkout's own `.phlo/logs`; only the phlo processes that a few
  tests start there still do.
