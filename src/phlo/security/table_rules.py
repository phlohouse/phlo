"""Whether the project's rules let somebody do something with a table."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import (
        AuthorizationPolicyBackend,
        DecisionContext,
        Principal,
    )


class RulesUnavailable(RuntimeError):
    """The rules cannot be asked now, so nothing is allowed."""


def allows(
    backend: AuthorizationPolicyBackend,
    principal: Principal,
    action: str,
    context: DecisionContext,
    *resource_ids: str,
    resource_type: str = "dataset",
) -> bool:
    """Whether a rule allows ``action`` on one of the names, and no rule denies any."""
    from phlo.capabilities.interfaces import ResourceRef

    reasons = set()
    allowed = False
    for resource_id in resource_ids:
        resource = ResourceRef(resource_type=resource_type, resource_id=resource_id)
        decision = backend.explain_decision(principal, action, resource, context)
        reasons.add(decision.reason_code)
        allowed = allowed or decision.allowed
    if "backend_unavailable" in reasons:
        raise RulesUnavailable("Authorization is unavailable.")
    return allowed and "explicit_deny" not in reasons


def allows_on_table(
    backend: AuthorizationPolicyBackend,
    principal: Principal,
    action: str,
    context: DecisionContext,
    *,
    env: str,
    table: str,
) -> bool:
    """Whether ``principal`` may take ``action`` on ``table`` (``schema.name``) of ``env``.

    A rule can name the table alone, or with its environment.
    """
    name = table.lower()
    return allows(backend, principal, action, context, f"env={env}|table_name={name}", name)
