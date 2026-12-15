### Changed
- phlo: packages extend service images through one generic contract. Images that accept additions declare `build.extension_point` (Dagster and the Phlo API offer `phlo-runtime`) and mark where contributed build stages and runtime steps go; packages register an `ImageBuildContribution` under the `phlo.image_builds` entry point, used only when the project needs it. An extended image is built locally; a contributor that fails stops `phlo services init` (ADR 0121).
- phlo-transform: the engine build stage, `PHLO_TRANSFORM_*` build arguments and approved-binary option now come from the phlo-transform package, so lakehouses that do not use it no longer get them in their Dagster and API Dockerfiles or Compose file. The approved prebuilt engine now also reaches the Dagster image.
- phlo-api: the API mounts one `.phlo/editors` directory for editors that packages add to Observatory, instead of a phlo-transform directory; phlo-transform keeps its drafts in `.phlo/editors/transform` (drafts in the old `.phlo/transform-editor` are not carried over).
- phlo-api: the image no longer keeps a list of package extras in its Dockerfile; after installing, the build log names any `PHLO_API_EXTRAS` entry the installed phlo-api does not publish (until now these were dropped silently).

### Removed
- phlo: `TransformationProviderPlugin.get_image_build_args` and the service manifest `build.local_args` key; use an `ImageBuildContribution` instead.

### Fixed
- phlo: `phlo upgrade` creates the writable directories a service binds before running that service's migration container, so a release that adds a bind (such as `.phlo/editors`) no longer fails the upgrade and rolls back.
