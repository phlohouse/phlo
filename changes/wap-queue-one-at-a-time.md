### Fixed
- phlo: two write-audit-publish launches of one asset that become ready at the same moment no longer both start, which left the second run held for a person (`target_hash_drift`). This goes for Dagster, Airflow and DBOS
- phlo: a launch whose computer slept while it was being prepared runs nothing if another launch of its assets started meanwhile

### Added
- tests: a TLA+ model of the write-audit-publish launch queue, which shows that runs of one asset never overlap and that no launch waits forever
