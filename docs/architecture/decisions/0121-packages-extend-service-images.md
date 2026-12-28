# ADR 0121: Packages extend service images through extension points

## Status

Accepted (2026-12-15).

- Decision owner: Phlo project maintainers
- Amends [ADR 0113](0113-phlo-transform-as-a-supported-transform-engine.md), decision 3 (how the engine reaches the images).
- [ADR 0126](0126-phlo-transform-in-blessed-core.md) adds a sibling entry point group, `phlo.project_state`, for state packages keep inside the project.
- Decision 6 amended by [ADR 0122](0122-phlo-api-follows-installed-providers.md): unknown extras fail the build outside development stacks.

## Context

ADR 0113 compiled the phlo-transform engine into the Dagster and API images with a `phlo-transform-build` stage written into both Dockerfiles, `PHLO_TRANSFORM_*` build arguments in four service manifests, and a `get_image_build_args` hook on transformation providers. Every fresh lakehouse got that stage, its Rust toolchain settings and its arguments, whether or not phlo-transform was installed. The API Dockerfile also carried phlo-transform's approved-binary arguments and a hand-kept list of phlo-api extras. Core files naming one package breaks the rule that phlo is capability based: a second package with the same need would have to edit core Dockerfiles again.

## Decision

1. **Images offer extension points.** A service manifest sets `build.extension_point` (Dagster, its code server and daemon, and the Phlo API offer `phlo-runtime`). The bundled Dockerfile marks `# phlo:image-build-stages` before its runtime stage and `# phlo:image-build-runtime` inside it, and names its base `phlo-runtime-base` so contributed stages match the runtime's libc without repeating its digest.
2. **Packages contribute through one entry point group.** `phlo.image_builds` entries are called with the project root and return an `ImageBuildContribution` (name, extension points, stages, runtime steps, build arguments) or `None` when the project does not need one. Core never names a package.
3. **`phlo services init` renders and builds locally.** Contributions are inserted after the markers in the generated Dockerfile; with none, the file is byte-identical to the bundled one. Contributed build arguments reach Compose as `${NAME:-value}`, so `phlo.yaml` `env:` still wins, and an extended image gets a name of its own, made from what goes into it, so it is built rather than pulled, and built again after a change. A project's own Dockerfile override is left alone.
4. **Fail closed.** A contributor that raises or returns the wrong type stops generation; an image is never quietly built without what an in-use package needs.
5. **phlo-transform moves onto it.** Its compile stage, approved-binary stage and runtime install live in `phlo_transform.image_build`, applied only when the project selects phlo-transform or has a workspace. `TransformationProviderPlugin.get_image_build_args` and `build.local_args` are removed (pre-1.0, no users).
6. **The API image checks extras against phlo-api's own metadata** (`Provides-Extra`) instead of a list of package names in the Dockerfile. It warns in the build log rather than failing, because a newer phlo CLI can ask a published phlo-api for an extra it only gains in the next release (the old list accepted such names silently).

## Consequences

- A lakehouse without phlo-transform has no transform stage, argument or toolchain in its generated Dockerfiles or Compose file.
- The approved prebuilt engine (`PHLO_TRANSFORM_BINARY`, `PHLO_TRANSFORM_SHA256`) now works for the Dagster image too, and only in projects that use phlo-transform.
- A shared-layout project keeps its committed `.phlo` Dockerfiles until `phlo services init --force`, as before; the stale-input check at `phlo services start --build` compares against the rendered file.
- A misspelt API extra no longer fails the build before installing; the build log names every extra the installed phlo-api does not publish.

## Alternatives considered

- **Keep the stage and make it a no-op without the argument.** Rejected: that is what ADR 0113 did, and it still bakes one package into core files.
- **Per-package Dockerfile overrides through `services.<name>.files`.** Rejected: that is the user's escape hatch, and two packages could not both replace the same file.
