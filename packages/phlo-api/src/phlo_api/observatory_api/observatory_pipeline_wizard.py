"""What the installed packages offer for making a pipeline in Observatory."""

from __future__ import annotations

import importlib
from typing import Any

from phlo.logging import get_logger

from phlo_api.errors import BackendUnavailableError

logger = get_logger(__name__)

PIPELINE_WIZARD_PLUGIN_TYPES = (
    "ingestion_provider",
    "transformation_provider",
    "quality_provider",
    "orchestrator",
    "resource_provider",
    "service",
)
# "page" is a page that the package brings to Observatory, for anything that a form cannot ask.
SOURCE_KIND_FLOWS = ("csv-table", "workbooks", "page", "file-upload", "fields")
# Fields every form-based source contribution declares, so the authoring
# request can name its target without knowing the provider.
SOURCE_KIND_TARGET_FIELDS = ("domain", "table_name", "unique_key")


def _append_pipeline_contributions(
    loader: Any, contributions: list[dict[str, Any]], seen_ids: set[str]
) -> None:
    """Keep first-seen contributions, including those yielded before a loader fails."""
    if not callable(loader):
        return
    try:
        for item in loader():
            contribution = item.to_browser_dict()
            contribution_id = str(contribution.get("id") or "")
            if contribution_id in seen_ids:
                continue
            seen_ids.add(contribution_id)
            contributions.append(contribution)
    except Exception:
        return


def list_pipeline_wizard_contributions() -> list[dict[str, Any]]:
    """Return package-provided pipeline wizard contributions."""

    contributions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for loader in _pipeline_wizard_loaders():
        _append_pipeline_contributions(loader, contributions, seen_ids)
    return contributions


def _pipeline_wizard_loaders() -> list[Any]:
    """Return each installed plugin's pipeline wizard contribution loader."""

    from phlo.plugins.discovery import discover_plugins, get_global_registry

    loaders: list[Any] = []
    registry = get_global_registry()
    for plugin_type in PIPELINE_WIZARD_PLUGIN_TYPES:
        try:
            discover_plugins(plugin_type=plugin_type, auto_register=True)
        except Exception:
            continue
        for plugin_name in registry.list(plugin_type):
            plugin = registry.get(plugin_type, plugin_name)
            if plugin is None:
                continue
            loader = getattr(plugin, "get_pipeline_wizard_contributions", None)
            if not callable(loader):
                try:
                    module = importlib.import_module(plugin.__class__.__module__)
                except Exception:
                    module = None
                loader = getattr(module, "get_pipeline_wizard_contributions", None)
            if callable(loader):
                loaders.append(loader)
    return loaders


def _authoring_providers_by_contribution() -> dict[str, str]:
    """Map each contribution id to the pipeline authoring provider that writes it."""

    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    providers: dict[str, str] = {}
    for spec in get_capability_registry().list("pipeline_authoring"):
        metadata = dict(getattr(spec, "metadata", None) or {})
        declared = metadata.get("contribution_ids") or [metadata.get("contribution_id")]
        for contribution_id in declared:
            if contribution_id:
                providers.setdefault(str(contribution_id), str(spec.name))
    return providers


def source_kind_for_flow(flow: str) -> dict[str, Any] | None:
    """Return the installed source kind for one of Observatory's own upload pages, if any.

    Any package can offer it: a source-stage contribution that declares the
    ``browser_flow`` and that an installed pipeline authoring provider writes.
    """
    return next(
        (
            kind
            for kind in list_source_kinds()
            if kind["flow"] == flow and kind["provider"] is not None
        ),
        None,
    )


def file_upload_source_kind() -> dict[str, Any]:
    """Return the source kind that loads reviewed file uploads, or say why there is none."""
    kind = source_kind_for_flow("file-upload")
    if kind is not None:
        return kind
    if any(
        (contribution.get("metadata") or {}).get("browser_flow") == "file-upload"
        for contribution in list_pipeline_wizard_contributions()
    ):
        raise BackendUnavailableError(
            "This project's tables have no branches, so an upload can't wait on one for review. "
            "Make a table from the file instead."
        )
    raise BackendUnavailableError(
        "No installed ingestion package can load CSV uploads. "
        "Install one that offers an upload source."
    )


def list_source_kinds() -> list[dict[str, Any]]:
    """Return the source kinds the installed packages can add, for the Sources page.

    A kind is a source-stage pipeline contribution. A contribution that uses
    the generic field form is listed only when an installed pipeline
    authoring provider declares it, so every listed kind can be created.
    """

    from phlo_api.table_branches import tables_have_branches

    providers = _authoring_providers_by_contribution()
    kinds: list[dict[str, Any]] = []
    for contribution in list_pipeline_wizard_contributions():
        if contribution.get("stage") != "source" or not contribution.get("id"):
            continue
        metadata = contribution.get("metadata") or {}
        flow = str(metadata.get("browser_flow") or "fields")
        if flow not in SOURCE_KIND_FLOWS:
            continue
        if metadata.get("needs_branches") and not tables_have_branches():
            continue
        if flow == "page" and not metadata.get("page"):
            logger.warning("source_kind_without_page", contribution_id=contribution["id"])
            continue
        provider = providers.get(str(contribution["id"]))
        if flow == "fields":
            names = {str(item.get("name")) for item in contribution.get("fields") or []}
            if provider is None or not set(SOURCE_KIND_TARGET_FIELDS) <= names:
                logger.warning(
                    "source_kind_skipped",
                    contribution_id=contribution["id"],
                    has_provider=provider is not None,
                    missing_fields=sorted(set(SOURCE_KIND_TARGET_FIELDS) - names),
                )
                continue
        kinds.append(
            {
                "id": contribution["id"],
                "package": contribution.get("package") or "",
                "label": contribution.get("label") or contribution["id"],
                "description": contribution.get("description") or "",
                "flow": flow,
                "page": metadata.get("page"),
                "next": metadata.get("next"),
                "provider": provider,
                "fields": contribution.get("fields") or [],
            }
        )
    return sorted(
        kinds, key=lambda kind: (SOURCE_KIND_FLOWS.index(kind["flow"]), kind["label"].lower())
    )
