"""Look up the installed enforcers of ``access_policies`` through the capability registry."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.security.access_policy import (
    CAPABILITY,
    KEY,
    AccessPolicies,
    parse_access_policies,
)


def check_access_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """Validate the policies and require an installed enforcer for them.

    Returns ``None`` when none are configured (the default: nothing else runs).
    Raises ``ValueError`` when they are invalid, when an enforcer rejects them,
    or when no installed component declares the ``access_policy_enforcer``
    capability.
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
    for spec in sorted(enforcers, key=lambda item: item.name):
        spec.provider.validate(policies)
    return policies
