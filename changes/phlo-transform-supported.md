### Added
- phlo: `phlo init --transform phlo-transform` starts a project on the Phlo Transform engine instead of dbt (adds the new `phlo[transform]` extra, selects the provider, writes a `phlo.toml` workspace); dbt stays the default
- phlo: optional `SessionQueryEngine` query-engine capability (`EngineSession`) that tells another SQL tool how to open its own session; Trino and DuckDB implement it
- phlo-dagster, phlo-api: images compile the phlo-transform engine from the revision the installed package pins (`PHLO_TRANSFORM_REF`, set by `phlo services init`), and a set `build.local_args` value builds the image locally instead of pulling it
- phlo-transform: nightly and pull-request lane runs a fresh phlo-transform project end to end on Trino/Iceberg/Nessie and on DuckLake

### Changed
- phlo-transform: supported optional (was development only); targets come from the query engine's session, so models build into DuckLake on the DuckLake stack, and nothing names an engine
- phlo-transform: `phlo transform install` builds the pinned engine revision with cargo; `--release VERSION` downloads a published release
- phlo-transform: the engine targets DuckDB 2.0.1, matching the DuckLake format phlo projects write

### Fixed
- phlo-transform: a Trino password is passed to the engine in its environment, never on its command line
- phlo-transform: a `.phlo/bin` engine built for another operating system (a macOS build seen from a Linux container) no longer shadows the engine in the image
