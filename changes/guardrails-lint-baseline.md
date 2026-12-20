### Changed
- phlo-pandera: the default partition date, the rolling-window start and the generated pipeline name use UTC instead of the host's local time.
- phlo-api: request and kernel log timestamps use UTC.
- phlo-loki: log timestamps are still naive local-time strings, now derived from a timezone-aware instant.
- phlo: `phlo.references.quote_identifier` delegates to `phlo.helpers.sql.quote_identifier` and keeps its `quote_char` keyword.

### Fixed
- phlo-ducklake: merge deduplication runs in a UTC session, so results no longer depend on the host timezone.
- phlo-api: notebook kernel package locations are resolved through symlinks, so macOS temporary directories match.
