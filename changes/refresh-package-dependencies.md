### Changed
- phlo: raise third-party dependency floors and pinned container images across provider packages to current stable releases
- phlo-api: require FastAPI 0.170 and, for the notebook host, DuckDB 2
- phlo-pandera: require pandas 3.1 and Arrow 27
- phlo-openmetadata: move to OpenMetadata 2.1, which migrates its database, so back it up before you upgrade
- phlo-postgrest: move to PostgREST 18, which drops the older JSPath syntax for `jwt-role-claim-key`
- phlo-polaris: move to Apache Polaris 1.10
