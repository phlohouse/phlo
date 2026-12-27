### Added

- Added three Hypothesis `RuleBasedStateMachine` suites exercising real in-process lifecycles against independent models: backup capture/prune/restore (`tests/backup/test_backup_lifecycle_machine.py`), DBOS launch/run/cancel/load/delete store (`tests/operations/test_dbos_lifecycle_machine.py`), and DuckLake DML/schema evolution/time travel (`tests/operations/test_ducklake_evolution_machine.py`).
