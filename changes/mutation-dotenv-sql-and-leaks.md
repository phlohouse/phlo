### Changed

- Extended weekly mutation testing to cover `phlo.config.dotenv` (`value_of`, `text_of`) and `phlo.helpers.sql` (`validate_read_only_sql`, `_only_reads`), added telemetry worker teardown in root `conftest.py`, expanded the nightly process leak check suites, and refreshed `SLOW_FILES` in `scripts/ci_shard.py` from measured test timings.
