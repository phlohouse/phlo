### Changed

- ci: Expanded the nightly `leak-check` job and `make test-leaks` to run the full non-integration suite with `-n 4 --dist loadfile`, enforcing `scripts/check_slow_tests.py --max-seconds 20` nightly and adding non-failing `--warn` annotations to PR unit shards.
- tests: Added SQLite round-trip Hypothesis tests and exact error-message checks for `phlo.helpers.sql.quote_identifier`, and wired `phlo.helpers.sql.quote_identifier` into weekly mutation testing.
- ci: Added a nightly `trino-integration` job that runs `TestTrinoIntegrationReal` against a pinned Trino container with `-p scripts.ci_required`.
- tests: Restored full 144 half-hour schedule evaluation coverage in `packages/phlo-dagster/tests/test_adapter_assets.py` for `test_a_schedule_runs_whatever_the_asset_reads`.
