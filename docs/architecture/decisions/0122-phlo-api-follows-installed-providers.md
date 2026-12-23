# ADR 0122: The Phlo API follows the project's providers, not lists in core

## Status

Accepted (2026-12-15).

- Decision owner: Phlo project maintainers
- Amends [ADR 0121](0121-packages-extend-service-images.md), decision 6 (unknown API extras now fail the build).
- Point 4 is replaced by [ADR 0147](0147-change-a-model-from-a-page.md): the API no longer mounts or writes a folder of models.

## Context

After ADR 0121 three places still named packages for the Phlo API:

- The CLI kept `DEFAULT_API_EXTRAS` (`dagster,dlt,iceberg,nessie,trino`), an `API_PROVIDER_EXTRAS` allow-list and an always-on `dagster,dlt` pair to choose `PHLO_API_EXTRAS`. A new provider package needed a core edit before the API image would install it.
- The development entrypoint mapped each extra to workspace packages with a hand-kept `case` list (and a special case for ClickStack's exporter).
- Notebook cells were promoted into a dbt folder (`workflows/transforms/dbt/models/notebooks`), mounted into every API container, whether or not the project used dbt.

ADR 0121 also made the API image warn, not fail, on an extra the installed phlo-api does not publish. The case it was written for is a development stack: the workspace phlo-api publishes `minio` and the released one does not, yet the workspace installs it when the container starts. Every other build should fail rather than ship an image without a provider the project selected.

## Decision

1. **phlo-api's published extras are the only list.** The CLI reads phlo-api's `Provides-Extra` metadata and keeps each extra named like something the project uses: the selected (or family default) table store, catalogue and query engine, an object store named in `phlo.yaml`, every installed query engine, ingestion and transformation provider, and every service that starts with the project (Dagster, MinIO, ClickStack). `PHLO_API_EXTRAS` is always written for a stack with the API. A new provider needs only a phlo-api extra of its name.
2. **Development containers read the same metadata.** `phlo_api/dev_workspace.py`, run from the mounted workspace with the standard library, maps each extra to its workspace packages (and the workspace packages those depend on) from the workspace phlo-api's `optional-dependencies`. An extra with third-party requirements stays an extra of phlo-api. An unpublished extra stops the container.
3. **Unknown extras fail the build, except in a development stack.** A Dockerfile can declare a `PHLO_DEV_MODE` build argument; `phlo services init --dev` sets it to `true` for `phlo_dev` services that declare it. The API image fails on any extra its phlo-api lacks unless that argument is `true`, where it names them and leaves them to the workspace.
4. **Notebook models belong to the transformation provider.** A transformation provider may return a `ModelPromotion` from `get_model_promotion()` (folder, label, notes and a `plan` that renders the files). phlo-dbt implements it; the API uses the project's active provider and refuses promotion when none takes models. `phlo services init` writes the provider's folder to `PHLO_NOTEBOOK_MODELS_DIR`, which the API mounts (a placeholder under `.phlo/` otherwise), and only files in that folder can be committed from Observatory. phlo-api gains a `dbt` extra so the API image has the provider.

## Consequences

- A project that does not use dbt mounts no dbt folder into the API, and Observatory names the project's own transformation tool when promoting.
- A dbt project's API image now installs phlo-dbt (and dbt-core), which the promotion code needs.
- The CLI no longer adds `dlt` and `dagster` unconditionally: they come from the installed ingestion provider and the running Dagster service.
- A release build that asks for an extra its phlo-api does not publish fails instead of producing an image without that provider.

## Alternatives considered

- **Keep the warning.** Rejected: outside development it hides a missing provider until runtime.
- **Keep promotion in phlo-api with a provider hook for the folder only.** Rejected: the SQL rewriting (`ref()`, `source()`, the YAML file) is dbt's format, so it belongs to phlo-dbt.
