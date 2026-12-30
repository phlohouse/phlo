"""Orchestrator adapter plugin classes.

This module defines plugin types for orchestrator integration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from phlo.plugins.base.plugin import Plugin

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec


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

    def code_location(self) -> str:
        """The code location this orchestrator serves the project's assets from.

        ``phlo services init`` writes it as an environment's ``dagster_location``
        and the Observatory scopes runs to environments by it. Defaults to the
        adapter's name.
        """
        return self.metadata.name

    def run_ref_tag_services(self) -> frozenset[str]:
        """The generated services that together keep each run's ``phlo/ref`` tag.

        When a stack runs all of them, ``phlo services init`` asserts the
        environment-pinned ref/tag contract that Observatory's asset, job and
        branch actions require. Empty (the default) asserts nothing.
        """
        return frozenset()

    def looks_after_tables(self) -> bool:
        """Whether it acts, all the time, on the settings Observatory keeps for tables.

        Those open an incident for a late table, join small files, forget old
        versions and send a summary by email. Observatory leaves them out of its
        settings when nothing would act on them. The default says it does not.
        """
        return False

    def load_user_pipelines(self) -> None:
        """Import the project's pipeline modules so their decorators register specs.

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
