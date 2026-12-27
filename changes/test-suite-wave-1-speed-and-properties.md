### Changed
- tests: speed up `phlo-dbos` contested lock/cancel tests, `phlo-dagster` retry
  delay test, and 23 `tests/cli/` suites via opt-in `installed_once` manifest
  reuse; add domain-located Hypothesis property tests for `backup.cron`,
  `backup.prune`, `capabilities.refs`, `helpers.sql`, `redact_sensitive_text`,
  `pii`, `config.env`, `asset_selection`, and `ci_shard.balanced_shards`; update
  `SLOW_FILES` weights in `scripts/ci_shard.py`.
