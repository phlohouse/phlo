### Changed
- phlo: `phlo services init` chooses the Phlo API's provider extras from phlo-api's published extras and what the project selects, installs and runs, instead of lists in the CLI. `PHLO_API_EXTRAS` is now always written for stacks with the API (ADR 0122).
- phlo-api: development containers map extras to workspace packages from phlo-api's own optional dependencies instead of a hand-kept list.
- phlo-api: promoting a notebook cell uses the project's transformation provider (`TransformationProviderPlugin.get_model_promotion`). phlo-dbt provides dbt models; the API mounts the provider's folder through `PHLO_NOTEBOOK_MODELS_DIR` rather than always mounting a dbt folder, and Observatory names the provider. phlo-api gains a `dbt` extra.

### Fixed
- phlo-api: building the API image with an extra the installed phlo-api does not publish fails again, so a selected provider is never silently left out. Development stacks (`phlo services init --dev`) pass `PHLO_DEV_MODE=true` to the build, where the workspace installs such extras at start.
