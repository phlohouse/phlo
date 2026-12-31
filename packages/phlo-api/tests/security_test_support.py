"""Explicit authenticated clients for API contract tests.

The production app has no test principal.  These helpers install a tiny
request-header authentication provider and a finite role policy only for the
duration of each client request, so tests must name the principal they intend
to exercise.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

import pytest
from anyio.from_thread import start_blocking_portal
from fastapi.testclient import TestClient
from phlo.capabilities import (
    AuthenticationProviderSpec,
    AuthorizationPolicyBackendSpec,
    AuthPrincipal,
    clear_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.capabilities.interfaces import Principal, RequestContext
from phlo.rbac.models import CanonicalAction
from phlo.security.adapters import EnforcementResult

from phlo_api.main import app

_TEST_CLIENT = "test-client"
PrincipalName = Literal["viewer", "analyst", "operator", "admin"]

_READ_ACTIONS = {
    CanonicalAction.TABLE_READ.value,
    CanonicalAction.ASSET_READ.value,
    CanonicalAction.SERVICE_READ.value,
    CanonicalAction.SETTINGS_READ.value,
    CanonicalAction.OBJECT_READ.value,
    CanonicalAction.CATALOG_READ.value,
    CanonicalAction.DATA_CATALOG_READ.value,
    CanonicalAction.PLATFORM_METADATA_READ.value,
    CanonicalAction.OBSERVABILITY_READ.value,
    CanonicalAction.MAINTENANCE_READ.value,
    CanonicalAction.RUN_READ.value,
    CanonicalAction.AUDIT_READ.value,
}
_ANALYST_ACTIONS = _READ_ACTIONS | {CanonicalAction.TABLE_QUERY.value}
_OPERATOR_ACTIONS = _ANALYST_ACTIONS | {
    CanonicalAction.TABLE_WRITE.value,
    CanonicalAction.TABLE_PUBLISH.value,
    CanonicalAction.ASSET_EXECUTE.value,
    CanonicalAction.SERVICE_MANAGE.value,
    CanonicalAction.SETTINGS_MANAGE.value,
    CanonicalAction.OBJECT_WRITE.value,
    CanonicalAction.CATALOG_MANAGE.value,
    CanonicalAction.DATA_CATALOG_EDIT.value,
    CanonicalAction.RUN_EXECUTE.value,
    CanonicalAction.RUN_MANAGE.value,
}
_ADMIN_ACTIONS = _OPERATOR_ACTIONS | {
    CanonicalAction.ADMIN_READ.value,
    CanonicalAction.ADMIN_MANAGE.value,
}
_ACTIONS_BY_PRINCIPAL: dict[PrincipalName, set[str]] = {
    "viewer": _READ_ACTIONS,
    "analyst": _ANALYST_ACTIONS,
    "operator": _OPERATOR_ACTIONS,
    "admin": _ADMIN_ACTIONS,
}
_SCOPES_BY_PRINCIPAL: dict[PrincipalName, tuple[str, ...]] = {
    "viewer": ("project:read",),
    "analyst": ("project:read", "lakehouse:read", "lakehouse:query"),
    "operator": ("project:read", "project:write", "lakehouse:read", "lakehouse:operate"),
    "admin": ("admin", "project:read", "project:write", "lakehouse:read", "lakehouse:operate"),
}


class _HeaderAuthenticationProvider:
    def current_principal(self, request: RequestContext) -> AuthPrincipal | None:
        name = request.headers.get("x-test-principal")
        if name not in _ACTIONS_BY_PRINCIPAL:
            return None
        return AuthPrincipal(
            subject=request.headers.get("x-test-subject") or f"test:{name}",
            principal_type="user",
            email=request.headers.get("x-test-email"),
            groups=(f"{name}s" if name != "admin" else "admin",),
            claims={"scopes": list(_SCOPES_BY_PRINCIPAL[name])},
            attributes={"test_principal": name},
        )


def _backend() -> DefaultAuthorizationPolicyBackend:
    policies: list[dict[str, Any]] = []
    # A token of PHLO_API_TOKENS that may change things counts as a developer.
    actions_by_role = {**_ACTIONS_BY_PRINCIPAL, "developer": _OPERATOR_ACTIONS}
    for role, actions in actions_by_role.items():
        for action in actions:
            policies.append(
                {
                    "policy_id": f"test-{role}-{action}",
                    "effect": "allow",
                    "principal": {"roles": [role]},
                    "action": action,
                    "resource": {"type": "*", "id_pattern": "*"},
                }
            )
    return DefaultAuthorizationPolicyBackend(policies=policies)


class _AuthenticatedTestClient(TestClient):
    def __init__(self, principal: PrincipalName) -> None:
        super().__init__(app, headers={"X-Test-Principal": principal})

    def request(self, *args: Any, **kwargs: Any):
        if os.environ.get("PHLO_AUTHENTICATION_PROVIDER") == _TEST_CLIENT:
            return super().request(*args, **kwargs)
        # Swapping per request keeps tests that exercise real providers isolated from these.
        with signed_in_by_header():
            return super().request(*args, **kwargs)


@contextmanager
def signed_in_by_header() -> Iterator[None]:
    """Sign requests in by their header for a while, then bring back what was there."""
    registry = get_capability_registry()
    previous_auth = registry.list("authentication_provider")
    previous_backend = registry.list("authorization_policy_backend")
    names = ("PHLO_AUTHENTICATION_PROVIDER", "PHLO_AUTHORIZATION_BACKEND")
    previous_names = {name: os.environ.get(name) for name in names}
    register_capability(
        "authentication_provider",
        AuthenticationProviderSpec(name=_TEST_CLIENT, provider=_HeaderAuthenticationProvider()),
    )
    register_capability(
        "authorization_policy_backend",
        AuthorizationPolicyBackendSpec(name=_TEST_CLIENT, provider=_backend()),
    )
    os.environ.update(dict.fromkeys(names, _TEST_CLIENT))
    try:
        yield
    finally:
        clear_capabilities("authentication_provider")
        clear_capabilities("authorization_policy_backend")
        for spec in previous_auth:
            register_capability("authentication_provider", spec)
        for spec in previous_backend:
            register_capability("authorization_policy_backend", spec)
        for name, value in previous_names.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextmanager
def client_that_stays(principal: PrincipalName) -> Iterator[TestClient]:
    """A client whose event loop and sign-in stay, for work that goes on after an answer.

    The app's own start is left out, because it connects to a real lakehouse.
    """
    client = authenticated_client(principal)
    with signed_in_by_header(), start_blocking_portal() as portal:
        client.portal = portal
        yield client


def authenticated_client(principal: PrincipalName) -> TestClient:
    """Create a client with an explicitly named narrow test principal."""
    return _AuthenticatedTestClient(principal)


@pytest.fixture(name="regulated_api_boundary")
def _regulated_api_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run API authorization expectations through an explicit regulated boundary."""
    from phlo_api import security_manifest

    monkeypatch.setenv("PHLO_REGULATED", "true")
    monkeypatch.setattr(security_manifest, "is_regulated", lambda: True)

    def enforce_with_test_backend(
        *, principal: Any, action: Any, resource: Any, context: Any, otherwise: Any = None, **_: Any
    ) -> EnforcementResult:
        backend = security_manifest.get_authorization_backend()
        if backend is None:
            return EnforcementResult.error(reason_code="backend_unavailable")
        test_role = principal.attributes.get("test_principal")
        who = Principal(
            subject=principal.subject,
            principal_type=principal.principal_type,
            roles=(test_role,) if isinstance(test_role, str) else principal.groups,
            attributes=principal.attributes,
        )
        decision = backend.explain_decision(who, action, resource, context)
        if decision.allowed or (otherwise is not None and otherwise(backend, who)):
            return EnforcementResult.allow()
        return EnforcementResult.deny(reason_code=decision.reason_code)

    monkeypatch.setattr(security_manifest, "enforce", enforce_with_test_backend)
