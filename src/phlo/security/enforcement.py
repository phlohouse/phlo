"""Core enforcement engine for regulated access.

This module provides the core enforcement path owned by phlo.security.
It is invoked by surface adapters to make authorization decisions.

The EnforcementContext is a process-scoped singleton that owns:
- Identity bridge (for principal canonicalization)
- Authorization policy backend (for PDP decisions)
- Audit event emitter (for canonical audit events)

In regulated mode, the context initializes eagerly at first access.
In non-regulated mode, components are initialized lazily on first use.

Core enforcement must NOT import FastAPI, Click, or Dagster/Starlette types.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.security.adapters import EnforcementResult

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import (
        AuthorizationDecision,
        AuthorizationPolicyBackend,
        DecisionContext,
        Principal,
        ResourceRef,
    )
    from phlo.identity.bridge import IdentityBridge

logger = get_logger(__name__)


def _is_regulated() -> bool:
    """Check if regulated mode is active."""
    try:
        from phlo.security.mode import is_regulated

        return is_regulated()
    except Exception:
        return False


class EnforcementContext:
    """Process-scoped singleton for core enforcement.

    Holds the shared infrastructure for all regulated surface enforcement:
    identity bridge, authorization policy backend, and audit emitter.
    Adapters do not hold their own cached instances of these — they use
    EnforcementContext.get_instance() which owns the singleton.

    In regulated mode: components are initialized eagerly at first access.
    In non-regulated mode: components are initialized lazily on first use.

    Thread-safe initialization using double-checked locking.
    """

    _instance: EnforcementContext | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._identity_bridge: IdentityBridge | None = None
        self._authorization_backend: AuthorizationPolicyBackend | None = None
        self._audit_emitter: Any = None
        self._initialized = False
        self._init_lock = threading.Lock()
        self._regulated = _is_regulated()

    @classmethod
    def get_instance(cls) -> EnforcementContext:
        """Return the process-scoped EnforcementContext singleton."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = cls()
                    if instance._regulated:
                        instance._initialize_eagerly()
                    cls._instance = instance
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance. For testing only."""
        with cls._lock:
            cls._instance = None

    def _initialize_eagerly(self) -> None:
        """Eagerly initialize all components.

        Called automatically when regulated mode is active and instance
        is first created. Can also be called manually to force eager init.
        """
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            if self._authorization_backend is None:
                self._init_authorization_backend()
            if self._identity_bridge is None:
                self._init_identity_bridge()
            if self._audit_emitter is None:
                self._init_audit_emitter()
            self._initialized = True

    def _init_identity_bridge(self) -> None:
        """Initialize the identity bridge."""
        from phlo.identity.bridge import create_regulated_bridge

        self._identity_bridge = create_regulated_bridge(
            canonical_rbac=getattr(self.authorization_backend, "rbac", None)
        )

    def _init_authorization_backend(self) -> None:
        """Initialize the authorization backend."""
        from phlo.application.discovery import discover_capabilities
        from phlo.capabilities.resolver import resolve_capability
        from phlo.config.project import get_configured_authorization_backend_name

        discover_capabilities()
        configured_name = get_configured_authorization_backend_name() or ""

        result = resolve_capability(
            "authorization_policy_backend",
            configured_name or None,
        )
        if result is None:
            msg = (
                "Configured authorization_policy_backend is missing or ambiguous"
                if configured_name
                else "No authorization_policy_backend is configured"
            )
            raise RuntimeError(msg)
        self._authorization_backend = result.provider

    def _init_audit_emitter(self) -> None:
        """Initialize the audit emitter.

        With audit on (``api.audit`` in phlo.yaml, or regulated mode) the
        emitter also seals events into the durable metadata audit log. Without
        a metadata database there is no durable sink, so an emit that requires
        durability fails closed.
        """
        from phlo.audit.events import create_default_emitter
        from phlo.security.mode import audit_enabled

        emitter = create_default_emitter(surface="core")
        if audit_enabled():
            from phlo.compliance.audit.store import durable_audit_sink

            if (sink := durable_audit_sink()) is not None:
                emitter.add_sink(sink)
        self._audit_emitter = emitter

    @property
    def identity_bridge(self) -> IdentityBridge:
        """Identity bridge (eager in regulated mode, lazy otherwise)."""
        if self._identity_bridge is None:
            with self._init_lock:
                if self._identity_bridge is None:
                    if self._authorization_backend is None:
                        self._init_authorization_backend()
                    self._init_identity_bridge()
        bridge = self._identity_bridge
        if bridge is None:
            raise RuntimeError("Identity bridge initialization did not produce a bridge")
        return bridge

    @property
    def authorization_backend(self) -> AuthorizationPolicyBackend:
        """Authorization backend (eager in regulated mode, lazy otherwise)."""
        if self._authorization_backend is None:
            with self._init_lock:
                if self._authorization_backend is None:
                    self._init_authorization_backend()
        backend = self._authorization_backend
        if backend is None:
            raise RuntimeError("Authorization backend initialization did not produce a backend")
        return backend

    @property
    def audit_emitter(self) -> Any:
        """Audit emitter (eager in regulated mode, lazy otherwise)."""
        if self._audit_emitter is None:
            with self._init_lock:
                if self._audit_emitter is None:
                    self._init_audit_emitter()
        return self._audit_emitter

    def canonicalize(self, auth_principal: Any) -> Principal:
        """Canonicalize only a validated AuthPrincipal via the identity bridge."""
        from phlo.capabilities.interfaces import AuthPrincipal

        if not isinstance(auth_principal, AuthPrincipal):
            raise TypeError("Core enforcement requires an AuthPrincipal")
        rbac = getattr(self.authorization_backend, "rbac", None)
        if self.identity_bridge.config.canonical_rbac is not rbac:
            # Someone changed the access files.
            self._init_identity_bridge()
        return self.identity_bridge.canonicalize(auth_principal)


def _decide(
    principal: Any,
    action: str,
    resource: ResourceRef,
    context: DecisionContext | None,
    otherwise: Callable[[AuthorizationPolicyBackend, Principal], bool] | None = None,
) -> tuple[EnforcementResult, Principal | None]:
    """The decision, and who it is about unless that could not be told."""
    ctx = EnforcementContext.get_instance()

    try:
        backend = ctx.authorization_backend
    except Exception:
        logger.exception("authorization_backend_failed")
        return EnforcementResult.error(
            reason_code="backend_unavailable",
            explanation="Authorization backend failed",
        ), None

    try:
        canonical_principal = ctx.canonicalize(principal)
    except Exception:
        logger.exception("identity_canonicalization_failed")
        return EnforcementResult.error(
            reason_code="canonicalization_failed",
            explanation="Failed to canonicalize principal",
        ), None

    try:
        decision: AuthorizationDecision = backend.explain_decision(
            canonical_principal, action, resource, context
        )
        allowed = decision.allowed or (
            otherwise is not None
            and decision.reason_code != "backend_unavailable"
            and otherwise(backend, canonical_principal)
        )
    except Exception:
        logger.exception("authorization_backend_failed")
        return EnforcementResult.error(
            reason_code="backend_unavailable",
            explanation="Authorization backend failed",
        ), None

    if allowed:
        return EnforcementResult.allow(), canonical_principal
    return EnforcementResult.deny(
        reason_code=decision.reason_code or "explicit_deny",
        policy_id=decision.policy_id,
        explanation=decision.explanation,
    ), canonical_principal


def would_allow(
    principal: Any,
    action: str,
    resource: ResourceRef,
    context: DecisionContext | None = None,
    otherwise: Callable[[AuthorizationPolicyBackend, Principal], bool] | None = None,
) -> EnforcementResult:
    """Say what the decision would be, for someone who only asks. It is not recorded.

    Never let anything happen on this answer alone: what does something calls :func:`enforce`.
    """
    return _decide(principal, action, resource, context, otherwise)[0]


def enforce(
    principal: Any,
    action: str,
    resource: ResourceRef,
    context: DecisionContext | None = None,
    request_id: str | None = None,
    surface: str = "unknown",
    correlation_id: str | None = None,
    require_durable_audit: bool = False,
    otherwise: Callable[[AuthorizationPolicyBackend, Principal], bool] | None = None,
) -> EnforcementResult:
    """Make an authorization decision and emit a canonical audit event.

    Core enforcement entrypoint for surface adapters: canonicalizes the
    principal, resolves the PDP, and returns an allow, deny, or error
    EnforcementResult. With ``require_durable_audit``, a permitted operation
    fails closed unless its audit event persists to a durable sink. ``otherwise`` can
    still let in someone whom the backend refuses; the event has the final answer.
    """
    result, canonical_principal = _decide(
        principal, action, resource, context, otherwise
    )
    if canonical_principal is None:
        return result
    ctx = EnforcementContext.get_instance()

    try:
        ctx.audit_emitter.emit_authorization(
            surface=surface,
            action=action,
            resource_type=resource.resource_type,
            resource_id=resource.resource_id,
            actor_subject=canonical_principal.subject,
            actor_type=canonical_principal.principal_type,
            actor_roles=canonical_principal.roles,
            authentication_source=canonical_principal.attributes.get(
                "authentication_source", "unknown"
            ),
            decision=result.variant,
            reason_code=result.reason_code or "",
            policy_id=result.policy_id,
            request_id=request_id,
            correlation_id=correlation_id,
            require_durable=require_durable_audit,
        )
    except Exception:
        logger.exception("audit_emission_failed")
        if require_durable_audit and result.allowed:
            return EnforcementResult.error(
                reason_code="audit_persistence_failed",
                explanation="Required durable audit persistence failed",
            )

    return result
