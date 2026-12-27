### Fixed

- Fixed `phlo.config.dotenv.text_of` to quote values beginning with `#` so writing and re-reading dotenv files preserves leading `#` characters instead of parsing them as comments.

### Changed

- Hardened Hypothesis property suites with independent oracles: DuckDB round-trip oracle for `literal`, `sqlglot` parser oracle for `validate_read_only_sql`, brute-force minute-scan and DST transition checks for `phlo.backup.cron`, full write/read round-trip for `phlo.config.dotenv`, and wider secret formats including nested JSON for `redact_sensitive_text`.
