"""Dagster orchestration adapter package for Phlo.

This package provides the Dagster-based orchestration layer for Phlo data pipelines.
It bridges Phlo's capability-based architecture with Dagster's asset-centric execution model.

Key Components:
    - DagsterOrchestratorAdapter: Translates Phlo capability specs into Dagster definitions
    - DagsterServicePlugin: Manages Dagster webserver and daemon services
    - DagsterExtensionPlugin: Extensibility interface for custom Dagster plugins
    - Framework definitions: Entry point for user workflow discovery
    - DagsterRegulatedSurfaceAdapter: Regulated surface adapter for Dagster GraphQL API
    - DagsterGraphQLAuthorizationMiddleware: GraphQL middleware for authorization enforcement

Integration Points:
    - Translates AssetSpec objects into @asset decorated functions
    - Converts AssetCheckSpec into Dagster asset checks
    - Maps ResourceSpec to Dagster resources
    - Supports partitioned assets (daily, etc.)
    - Handles Dagster-specific configuration (freshness policies, automation conditions)

Example:
    Basic usage within a Phlo project::

        from phlo_dagster import DagsterServicePlugin

        # Service plugin handles container orchestration
        plugin = DagsterServicePlugin()

    Framework definitions entry point::

        # In workspace.yaml
        load_from:
          - python_module:
              module_name: phlo_dagster.framework.definitions

    Regulated surface adapter::

        from phlo_dagster.authorization import get_adapter

        adapter = get_adapter()
        adapter.install(dagster_webserver_instance)
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_dagster.authorization import get_adapter
    from phlo_dagster.authorization_middleware import DagsterGraphQLAuthorizationMiddleware
    from phlo_dagster.daemon_identity import (
        PhloQueuedRunCoordinator,
        authorize_daemon_run,
        create_daemon_principal,
    )
    from phlo_dagster.dagster_ext import DagsterExtensionPlugin
    from phlo_dagster.plugin import DagsterServicePlugin
    from phlo_dagster.run_evidence import DagsterRunEvidenceSource
    from phlo_dagster.settings import DagsterSettings, get_settings

#: Where each public name lives. The names load on first use, so importing a
#: submodule (the CLI loads ``phlo_dagster.cli_materialize`` on every
#: ``phlo materialize``) does not import Dagster itself, about 0.5 s.
_EXPORTS = {
    "DagsterServicePlugin": "phlo_dagster.plugin",
    "DagsterExtensionPlugin": "phlo_dagster.dagster_ext",
    "DagsterSettings": "phlo_dagster.settings",
    "get_settings": "phlo_dagster.settings",
    "get_adapter": "phlo_dagster.authorization",
    "DagsterGraphQLAuthorizationMiddleware": "phlo_dagster.authorization_middleware",
    "DagsterRunEvidenceSource": "phlo_dagster.run_evidence",
    "PhloQueuedRunCoordinator": "phlo_dagster.daemon_identity",
    "authorize_daemon_run": "phlo_dagster.daemon_identity",
    "create_daemon_principal": "phlo_dagster.daemon_identity",
}

__all__ = [
    "DagsterServicePlugin",
    "DagsterExtensionPlugin",
    "DagsterSettings",
    "get_settings",
    "get_adapter",
    "DagsterGraphQLAuthorizationMiddleware",
    "DagsterRunEvidenceSource",
    "PhloQueuedRunCoordinator",
    "authorize_daemon_run",
    "create_daemon_principal",
]

__version__ = version("phlo-dagster")


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
