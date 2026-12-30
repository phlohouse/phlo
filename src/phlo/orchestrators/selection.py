"""Select the active orchestrator adapter.

Resolves the adapter name (explicit argument, else PHLO_ORCHESTRATOR from the
environment or the project's ``phlo.yaml env:``, else the only installed
adapter, else "dagster") from the global registry after auto-discovery;
unknown names raise PhloConfigError with install suggestions.
"""

from __future__ import annotations

import os
from typing import cast

from phlo.config.settings import get_settings
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.plugins.base.orchestrator import OrchestratorAdapterPlugin
from phlo.plugins.discovery._plugin_loading import discover_plugins
from phlo.plugins.discovery.registry import get_global_registry

logger = get_logger(__name__)


DEFAULT_ORCHESTRATOR = "dagster"
_ENTRY_POINT_GROUP = "phlo.plugins.orchestrators"


def _configured_name() -> str | None:
    settings = get_settings()
    fields_set = getattr(settings, "model_fields_set", None)
    if fields_set is None or "phlo_orchestrator" in fields_set:
        value = str(getattr(settings, "phlo_orchestrator", "") or "").strip()
        if value:
            return value
    env_value = os.environ.get("PHLO_ORCHESTRATOR") or os.environ.get("PHLO_ORCHESTRATOR_NAME")
    if env_value and env_value.strip():
        return env_value.strip()
    try:
        from phlo.config.env import load_project_env

        project_env = load_project_env(include_os=False)
        value = project_env.get("PHLO_ORCHESTRATOR") or project_env.get("PHLO_ORCHESTRATOR_NAME")
    except (OSError, ValueError):
        value = None
    return value.strip() if value and value.strip() else None


def active_orchestrator_name(name: str | None = None) -> str:
    """Name of the orchestrator this project runs on, without importing any adapter.

    A project that installs exactly one orchestrator (``phlo init
    --orchestrator airflow`` installs Airflow and not Dagster) needs no setting.
    """
    if name and name.strip():
        return name.strip()
    configured = _configured_name()
    if configured:
        return configured
    from phlo.plugins.discovery._entry_points import entry_points_for_group

    installed = sorted({entry.name for entry in entry_points_for_group(_ENTRY_POINT_GROUP)})
    if len(installed) == 1:
        return installed[0]
    return DEFAULT_ORCHESTRATOR


def get_active_orchestrator(name: str | None = None) -> OrchestratorAdapterPlugin:
    """Return the configured orchestrator adapter."""
    orchestrator_name = active_orchestrator_name(name)
    logger.debug("orchestrator_selection_started", requested_name=orchestrator_name)

    discover_plugins(plugin_type="orchestrator", auto_register=True)
    registry = get_global_registry()
    adapter = cast(
        OrchestratorAdapterPlugin | None, registry.get("orchestrator", orchestrator_name)
    )
    if adapter is None:
        logger.warning(
            "orchestrator_not_installed",
            requested_name=orchestrator_name,
            available_orchestrators=registry.list("orchestrator"),
        )
        raise PhloConfigError(
            message=f"Orchestrator adapter '{orchestrator_name}' is not installed.",
            suggestions=[
                f"Install a package that provides '{orchestrator_name}'",
                "Set PHLO_ORCHESTRATOR to an installed adapter name",
            ],
        )
    logger.debug("orchestrator_selected", selected_name=orchestrator_name)
    return adapter


def runs_in_container() -> bool:
    """Whether the project's assets run in a container, so what its services did matters."""
    try:
        return get_active_orchestrator().exec_service_name() is not None
    except Exception:  # noqa: BLE001  # reason: only decides what is worth mentioning
        return True
