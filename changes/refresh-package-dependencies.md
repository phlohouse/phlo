### Changed
- phlo: raise third-party dependency floors and pinned container images across provider packages to current stable releases
- phlo-api: require FastAPI 0.170 and, for the notebook host, DuckDB 2
- phlo-pandera: require pandas 3.1 and Arrow 27
- phlo-postgrest: move to PostgREST 18, which drops the older JSPath syntax for `jwt-role-claim-key`

### Fixed
- phlo-kafka: keep events on the Kafka volume. Until now they were lost when its container was replaced, as an upgrade does
