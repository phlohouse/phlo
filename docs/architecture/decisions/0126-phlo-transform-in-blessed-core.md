# ADR 0126: phlo-transform in blessed core

## Status

Accepted (2026-12-17).

- Decision owner: Phlo project maintainers
- Amends [ADR 0113](0113-phlo-transform-as-a-supported-transform-engine.md) (support level, the unsupported features, the engine compile) and [ADR 0121](0121-packages-extend-service-images.md) (a second package entry point, for state).
- Amends [ADR 0048](0048-blessed-run-evidence-composition.md), decision 2: the root set's transform slot is filled by the project's transformation provider.

## Context

ADR 0113 made phlo-transform a supported optional engine with known gaps: no partitioned models, no native full refresh, only the Trino and DuckDB adapters (picked from a list in the adapter), and a 15 to 20 minute Rust compile on a project's first `phlo services start`. Transform runs emitted none of the hook events dbt runs emit, so the run-evidence store, catalogues and lineage sinks never saw phlo-transform tables, and the WAP run-evidence profile named `dbt.transform` as its only transform contributor. The engine keeps a record of each model's built version under `<workspace>/.phlo/transform/`, inside the project mount that `phlo backup` skips, so a restore brought back older tables under newer state, and the engine then skipped them as up to date. Testing that restore live showed the DuckLake stack's own lake files (`.phlo/ducklake`) were skipped the same way, so a DuckLake backup held no table data.

The maintainer asked for phlo-transform to be a full part of phlo now, next to dbt, rather than after v1.

## Decision

1. **phlo-transform joins blessed_core.** The package and a `phlo_transform_transformations` capability move into the blessed_core profile and its release gates. dbt stays the `phlo init` default; `phlo init --transform phlo-transform` chooses the other. The engine stays in its own repository, pinned by commit.
2. **The engine describes itself.** `phlo-transform capabilities --json` reports its adapters and features (`full_refresh`, `partition_key`, `list_incremental`, ...). The adapter passes any query engine's `EngineSession` to an adapter the binary reports, and checks a feature before passing its flag, so an older binary fails with a named reason instead of an unknown-flag error. No adapter list lives in phlo.
3. **Full refresh and daily partitions.** Every transform asset declares full-refresh support, and a `phlo/full_refresh_asset` run tag passes `--full-refresh`. Models with `@incremental partition=<column>` (one column) become daily-partitioned assets whose runs pass `--partition-key`; a run never mixes partitioned and unpartitioned models.
4. **Targets.** ClickHouse and Snowflake join Trino and DuckDB. Snowflake reaches phlo through a preview `phlo-snowflake` query engine (SQL API, token or key-pair auth). Postgres is not a target: phlo has no Postgres query engine.
5. **Prebuilt engine.** The engine repository publishes `ghcr.io/phlohouse/phlo-transform-engine:<commit>` (a scratch image holding a manylinux_2_28 binary, amd64 and arm64) for every main commit. phlo pins revision and digest; the image build copies the binary in, so nothing is compiled. `PHLO_TRANSFORM_REF=<commit>` still compiles another revision, and an approved binary still replaces both.
6. **Run evidence.** A transform run emits `transform.start` and `transform.end` (with the built relations) and `lineage.edges` from each model's upstream assets, like dbt. The provider contributes `phlo-transform.transform` to the WAP profile. The root set keeps its other five contributors and fills the transform slot with the active transformation provider's contribution (`PHLO_TRANSFORMATION_PROVIDER`); with no selection every installed transform contributor is required, and with none at all the profile is unavailable. Composition only adds requirements from the root set and its declared dependencies, so an installed but unused engine does not demand evidence the run never produces.
7. **State kept inside the project is backed up.** Packages register a `phlo.project_state` entry point returning project-relative paths they keep state in. `phlo services init` records them on every service that mounts the whole project as the `phlo.backup.state` label, and `phlo backup` archives and restores them with the rest of the project state. phlo-transform declares `<workspace>/.phlo/transform`; phlo-ducklake declares its local catalogue directory and data directory (`.phlo/ducklake` by default), which backups had silently skipped.
8. **The workflow wizard writes phlo-transform models.** A `WorkflowWizardContribution` may carry a server-side `scaffold` that writes its stage's files; the API calls it instead of rendering files itself. phlo-transform contributes `phlo-transform.model`: a cleaned model over the ingested table (newest row per key, or distinct rows) with not-null and unique tests on the key.

## Consequences

- The release gates now cover phlo-transform; the transform-stack lane (nightly and on changes) is its golden path, and it adds a daily-partitioned model and a backup and restore with an idle re-run after it.
- A first `phlo services start` of a phlo-transform project pulls a few megabytes instead of compiling for 15 to 20 minutes.
- Moving the engine is: merge the engine change, wait for its image, update `ENGINE_REVISION` and `ENGINE_IMAGE_DIGEST`.
- From 1.0.0 the package shares the blessed_core version (ADR 0053).
- Still not supported: a Postgres target, and Nessie non-main refs for the engine's own writes outside a WAP branch run.

## Alternatives considered

- **Keep phlo-transform optional until after v1.** The maintainer rejected waiting.
- **A second, phlo-transform WAP profile.** Two profiles would split run reports and WAP promotion by engine; one slot filled by the active provider keeps one profile.
- **Image build contributions declare state.** It would only reach packages that extend an image; DuckLake extends none.
- **Store engine state in the metadata Postgres.** It would be backed up by the existing dump, but the DuckLake stack has no Postgres and the engine's SQLite store needs no service; declaring the directory works for both.
