"""Look up the installed enforcers of ``access_policies`` through the capability registry."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.config.settings import get_settings
from phlo.security.access_policy import (
    CAPABILITY,
    KEY,
    AccessPolicies,
    parse_access_policies,
)

QUERY_ENGINE = "query_engine"


def selected_query_engine(project_config: Mapping[str, Any]) -> str | None:
    """Name the query engine ``project_config`` selects, as capability resolution would.

    ``None`` when the choice is ambiguous or nothing is installed.
    """
    override = get_settings().phlo_default_capabilities.get(QUERY_ENGINE)
    if override:
        return override
    capabilities = project_config.get("capabilities")
    defaults = capabilities.get("defaults") if isinstance(capabilities, Mapping) else None
    configured = defaults.get(QUERY_ENGINE) if isinstance(defaults, Mapping) else None
    if isinstance(configured, str) and configured:
        return configured
    names = sorted(spec.name for spec in get_capability_registry().list(QUERY_ENGINE))
    if len(names) == 1:
        return names[0]
    default = FAMILY_DEFAULT_CAPABILITIES.get(QUERY_ENGINE)
    return default if default in names else None


def check_access_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """Validate the policies and require the selected query engine to enforce them.

    Returns ``None`` when none are configured (the default: nothing else runs).
    Raises ``ValueError`` when they are invalid, when an enforcer rejects them,
    when no installed component declares the ``access_policy_enforcer``
    capability, or when the selected query engine is not among those that do
    (another engine enforcing them would leave the one people query open).
    """
    policies = parse_access_policies(project_config)
    if policies is None:
        return None
    discover_capabilities()
    enforcers = get_capability_registry().list(CAPABILITY)
    if not enforcers:
        raise ValueError(
            f"{KEY} is configured but no installed component declares the {CAPABILITY!r} "
            "capability, so nothing would enforce it. Install a query engine package that "
            "does, or remove the key."
        )
    names = sorted(spec.name for spec in enforcers)
    engine = selected_query_engine(project_config)
    if engine is not None and engine not in names:
        raise ValueError(
            f"{KEY} is configured but the selected query engine {engine!r} does not declare "
            f"the {CAPABILITY!r} capability (declared by: {', '.join(names)}), so queries on "
            "it would read the tables unmasked. Select one of those engines, or remove the key."
        )
    for spec in sorted(enforcers, key=lambda item: item.name):
        # Masks are written in the selected engine's dialect; another installed
        # engine nobody queries need not parse them.
        if engine is None or spec.name == engine:
            spec.provider.validate(policies)
    return policies
