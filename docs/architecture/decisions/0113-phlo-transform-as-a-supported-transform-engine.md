# ADR 0113: phlo-transform as a supported transform engine

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Amended by [ADR 0121](0121-packages-extend-service-images.md) (images) and [ADR 0126](0126-phlo-transform-in-blessed-core.md): phlo-transform is now blessed core, with partitions, full refresh, ClickHouse and Snowflake targets and a prebuilt engine image.
- Builds on the capability model of [ADR 0033](0033-hook-based-capability-plugins.md) and the engine attachment contract used by the DuckLake stack ([ADR 0089](0089-local-stack-ducklake-duckdb.md)).

## Context

The phlo-transform adapter (`packages/phlo-transform`) drove the Rust phlo-transform engine, but it was marked development only. The engine was not in any image: `phlo transform install` downloaded a binary for the host operating system into `.phlo/bin`, so a macOS binary ended up mounted into Linux containers. The adapter picked its engine adapter by name (`"trino"` or `"duckdb"`), passed the Trino password on the command line, and on the DuckLake stack wrote to a local DuckDB file instead of the lake. No CI job ran the real binary. `phlo init` had no way to choose it.

## Decision

1. **Engines describe a session; the adapter does not name engines.** A new core capability, `SessionQueryEngine`, returns an `EngineSession` (dialect, endpoint, user, password, catalog, schema, CA file, setup SQL). phlo-trino and phlo-duckdb implement it; phlo-duckdb's setup SQL installs extensions, creates secrets and attaches the engine's table store (DuckLake) through the existing `engine_attachment` contract. The adapter maps the session dialect to an engine adapter it ships with. An engine without a session, or with a dialect the engine has no adapter for, is refused with a setup error rather than guessed.
2. **Secrets stay off argv.** The Trino password goes in `PHLO_TRINO_PASSWORD` and DuckDB setup SQL in `PHLO_TRANSFORM_DUCKDB_SETUP`, both in the child process environment.
3. **The engine is compiled into the images from a pinned commit.** The adapter pins `ENGINE_REVISION`, a phlo-transform commit. Transformation providers can return image build arguments (`get_image_build_args`); phlo-transform returns `PHLO_TRANSFORM_REF` only for projects that use it. The Dagster and API Dockerfiles build the engine in a separate stage when the argument is set, and the service manifests mark it as a `local_args` build argument so those services build locally instead of pulling the published image. Projects on dbt get the same images as before. No engine release is needed to ship an engine fix: moving the pin is enough. ([ADR 0121](0121-packages-extend-service-images.md) replaced the build arguments, `local_args` and hard-coded Dockerfile stage with a contribution from the phlo-transform package.)
4. **Opt-in at init.** `phlo init --transform phlo-transform` adds the `transform` extra, sets the transformation provider in `phlo.yaml` and creates a workspace. dbt stays the default.
5. **Tested live.** A `transform-stack` workflow (pull requests touching the adapter, Dockerfiles or lane, and nightly) runs the golden path with `--transform phlo-transform` on the DuckLake stack and on the Trino, Iceberg and Nessie stack: ingest, build a model through Dagster, run workspace tests as checks, query the result through the API, and re-run unchanged.

## Consequences

- phlo-transform moves to supported_optional in the v1 support manifest, at alpha maturity.
- The first `phlo services start` of a phlo-transform project compiles the engine (about 15 to 20 minutes); BuildKit shares one compile across the services that need it.
- The engine's DuckDB must use the same DuckLake catalogue format as phlo's Python DuckDB, so the two are upgraded together.
- Partitioned models and native full refresh are still unsupported; ClickHouse and Postgres targets need engine adapters first.

## Alternatives considered

- **Download a released binary per platform.** Rejected: engine fixes would wait for an engine release, and the host-OS binary problem stays for mixed host and container use.
- **Publish engine-specific images.** Rejected for now: a second set of images to sign and publish for an optional engine.
