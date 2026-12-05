"""Orchestrator adapter plugin classes.

This module defines plugin types for orchestrator integration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec
from phlo.plugins.base.plugin import Plugin


class OrchestratorExtensionPlugin(Plugin, ABC):
    """Base class for plugins that contribute definitions to the running orchestrator.

    The orchestrator adapter discovers these through its own entry-point group and
    merges what ``get_definitions`` returns, so extensions depend only on core.
    """

    def get_definitions(self) -> Any:
        """Return the orchestrator definitions to merge (the adapter's native type)."""
        raise NotImplementedError

    def get_exports(self) -> dict[str, Any]:
        """Return exported symbols to attach to the ``phlo`` public API."""
        return {}

    def clear_registries(self) -> None:
        """Clear any global registries used by this plugin (module reload and tests)."""


class OrchestratorAdapterPlugin(Plugin, ABC):
    """Base class for orchestrator adapters."""

    def exec_service_name(self) -> str | None:
        """Return the primary service name for container-based CLI execution.

        Adapters that expose a long-running service container users can exec into
        should override this method. Adapters without a corresponding container
        can return ``None`` and callers should fall back to host execution.
        """
        return None

    def load_user_workflows(self) -> None:
        """Import the project's workflow modules so their decorators register specs.

        Lets CLI commands outside the orchestrator process (``phlo retention``)
        see the assets a project declares. Adapters that can do this override
        it; the default registers nothing.
        """
        return

    @abstractmethod
    def build_definitions(
        self,
        *,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> Any:
        """Build orchestrator-native definitions from normalized capability specs.

        Registers asset specs, asset-check specs, and the resources they require.
        """
        raise NotImplementedError
