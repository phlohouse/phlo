"""Authorization helpers for phlo-api.

This module provides authorization capability integration for FastAPI routes.
It implements role-based access control (RBAC) with canonical role mapping
from authentication groups.

In regulated mode, authorization is delegated to the core EnforcementContext
singleton which owns canonicalization, PDP decisions, and audit emission.
In non-regulated mode, the local authorization backend is used.

Key Functions:
    get_authorization_backend: Resolve the configured authorization backend.
    get_authorization_mode: Resolve optional/required route-guard behavior.
    resolve_request_principal: Resolve the authenticated request principal.

Route authorization for the versioned API is enforced centrally by
``phlo_api.security_manifest.install_manifest_enforcement``.

Environment Variables:
    PHLO_AUTHORIZATION_BACKEND: Name of the authorization backend to use.
        Required when multiple backends are installed.
    PHLO_REGULATED: Enable regulated mode (enables core enforcement).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any, TypeVar
from uuid import uuid4

from fastapi import Request
from phlo.capabilities import (
    AuthorizationPolicyBackend,
    AuthPrincipal,
    DecisionContext,
    Principal,
    list_capabilities,
    resolve_capability,
)
from phlo.config.process import get_process_settings
from phlo.identity.bridge import ROLE_IN_USE, IdentityBridge, IdentityBridgeConfig
from phlo.infrastructure.config import (
    get_api_authorization_config,
    get_configured_authorization_backend_name,
)
from phlo.logging import get_logger
from phlo.security import is_regulated
from phlo.security.enforcement import EnforcementContext
from phlo.security.mode import requires_http_authorization

from phlo_api.api.authentication import get_request_principal

logger = get_logger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

_ACTION_ADMIN_READ = "admin.read"
_ACTION_ADMIN_MANAGE = "admin.manage"
_AUTHORIZATION_BACKEND_ENV = "PHLO_AUTHORIZATION_BACKEND"
_AUTHORIZATION_MODE_ENV = "PHLO_AUTHORIZATION_MODE"
_AUTHORIZATION_MODE_OPTIONAL = "optional"
_AUTHORIZATION_MODE_REQUIRED = "required"


def _configured_authorization_backend_name() -> str | None:
    """Resolve the same backend name used by validation and core enforcement."""
    try:
        return get_configured_authorization_backend_name()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def get_authorization_backend() -> AuthorizationPolicyBackend | None:
    """Resolve the authorization policy backend capability.

    Returns None if no backend is configured. Raises RuntimeError when the
    configured backend is not registered or multiple backends are installed
    without an explicit selection.
    """
    backend_name = _configured_authorization_backend_name()
    result = resolve_capability("authorization_policy_backend", backend_name)
    if backend_name and result is None:
        raise RuntimeError(
            f"Authorization backend {backend_name!r} is not registered. "
            f"Set {_AUTHORIZATION_BACKEND_ENV} to a valid backend name."
        )

    if result is None:
        available_backends = list_capabilities("authorization_policy_backend")
        if not available_backends:
            logger.debug("no_authorization_backend_configured")
            return None
        if backend_name is None and len(available_backends) > 1:
            raise RuntimeError(
                "Multiple authorization backends are registered. "
                f"Set {_AUTHORIZATION_BACKEND_ENV} to one of: {', '.join(sorted(available_backends))}."
            )
        logger.debug("no_authorization_backend_configured")
        return None
    return result.provider


def get_authorization_mode() -> str:
    """Return how route guards behave when no authorization backend exists.

    Explicit environment values, then service-specific YAML, then top-level
    YAML keep their existing precedence. An unset mode resolves to ``required``
    when production HTTP authorization is required (ADR 0047) and to
    ``optional`` otherwise, so development stays opt-in.
    """
    configured_mode = get_process_settings().phlo_authorization_mode
    if configured_mode is not None:
        configured_mode = configured_mode.strip() or None
    if configured_mode is None:
        config = get_api_authorization_config()
        if config is not None and config.mode is not None:
            configured_mode = config.mode
        else:
            configured_mode = (
                _AUTHORIZATION_MODE_REQUIRED
                if requires_http_authorization()
                else _AUTHORIZATION_MODE_OPTIONAL
            )

    mode = configured_mode.strip().lower()
    if mode not in {_AUTHORIZATION_MODE_OPTIONAL, _AUTHORIZATION_MODE_REQUIRED}:
        raise RuntimeError(
            f"Invalid {_AUTHORIZATION_MODE_ENV} value {mode!r}. "
            f"Expected {_AUTHORIZATION_MODE_OPTIONAL!r} or {_AUTHORIZATION_MODE_REQUIRED!r}."
        )
    return mode


def create_decision_context(
    request: Request,
    environment: str | None = None,
) -> DecisionContext:
    """Create a DecisionContext populated from request metadata."""
    return DecisionContext(
        environment=environment,
        request_id=get_request_correlation_id(request),
        ip_address=request.client.host if request.client else None,
        attributes={
            "method": request.method,
            "path": request.url.path,
        },
    )


def get_request_correlation_id(request: Request) -> str:
    """Return the request correlation ID, generating one when missing."""
    state = getattr(request, "state", None)
    request_id = getattr(state, "request_id", None) if state is not None else None
    if not request_id:
        request_id = request.headers.get("x-request-id") or str(uuid4())
        if state is not None:
            state.request_id = request_id
    return request_id


def resolve_request_principal(request: Request, require_auth: bool = False) -> Principal | None:
    """Resolve the Principal from the request via the authentication provider.

    Falls back to an anonymous principal unless require_auth is set. In
    regulated mode canonicalization happens inside the enforcement call,
    not here.
    """
    auth_principal = get_request_principal(request)
    if auth_principal is None:
        if require_auth:
            return None
        return Principal(
            subject="anonymous",
            principal_type="user",
            roles=(),
        )
    # Resolving reads identity settings and the role store synchronously. One
    # request can check many operations (action availability checks dozens), so
    # resolve once per request and caller rather than blocking the event loop
    # for each check.
    cache = getattr(request.state, "phlo_resolved_principals", None)
    if not isinstance(cache, dict):
        cache = {}
        request.state.phlo_resolved_principals = cache
    key = id(auth_principal)
    if key not in cache:
        cache[key] = (auth_principal, _canonical_principal(auth_principal))
    return cache[key][1]


def _canonical_principal(auth_principal: Any) -> Principal:
    return role_bridge().canonicalize(auth_principal)


def held_roles(request: Request) -> tuple[str, ...]:
    """Every role of the caller, whichever one is in use now."""
    actor = get_request_principal(request)
    return () if actor is None else every_role(actor)


def every_role(actor: AuthPrincipal) -> tuple[str, ...]:
    """The roles that ``actor`` has now, without the choice of one of them."""
    attributes = {k: v for k, v in actor.attributes.items() if k != ROLE_IN_USE}
    return roles_in_use(replace(actor, attributes=attributes))


def roles_in_use(actor: AuthPrincipal) -> tuple[str, ...]:
    """The project's roles that count for ``actor`` now, not the groups they signed in with."""
    if is_regulated():
        return EnforcementContext.get_instance().canonicalize(actor).roles
    return _canonical_principal(actor).roles


def role_bridge() -> IdentityBridge:
    """The bridge that knows the project's roles and what each one includes."""

    # Subject assignments in access/roles.yaml live on the backend's
    # canonical RBAC; without it every OIDC user resolves with no roles.
    # A misconfigured backend selection is reported by enforcement; resolving
    # who the caller is must not turn it into an unhandled error.
    try:
        backend = get_authorization_backend()
    except RuntimeError:
        logger.warning("authorization_backend_unresolved_for_principal", exc_info=True)
        backend = None
    rbac = getattr(backend, "rbac", None)
    return IdentityBridge(IdentityBridgeConfig(canonical_rbac=rbac))
