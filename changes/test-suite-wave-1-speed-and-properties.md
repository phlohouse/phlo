### Changed
- tests: speed up `phlo-dbos` lock/cancel polling tests, `phlo-dagster` retry
  delay test, 23 `tests/cli/` suites via `installed_once` manifest reuse, and
  `test_cli_services_upgrade` hash-seed check; add Hypothesis property-based
  test suites for `refs`, `backup.cron`, `backup.prune`, `helpers.sql`,
  `redact_sensitive_text`, `pii`, `config.env`, `asset_selection`,
  `generated_stack.digest`, and `ci_shard.balanced_shards`; rebalance
  `SLOW_FILES` weights in `scripts/ci_shard.py`.
