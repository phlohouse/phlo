"""Production readiness preflight.

Evaluates whether a selected service set satisfies the v1 production trust and
readiness contract (ADR 0047). The report is read-only, stable,
JSON-serializable, deterministic, and secret-free.

State vocabulary (ADR 0047, decision 4):

- ``passed``: configured state is verified safe for this prerequisite.
- ``failed``: configured state is definitively unsafe or contradictory.
- ``unavailable``: required evidence cannot be obtained yet (for example a
  contributor that lands in Plans 004-005). For production-required checks both
  ``failed`` and ``unavailable`` fail the report; a check is never optimistically
  passed.
- ``not_applicable``: the selected stack genuinely does not use this component.
- ``not_enabled``: hardening the project has not turned on (sign-in, TLS,
  signed audit, an RBAC policy, separate workload identities). Phlo never
  decides these for the user, so an option left off passes with a warning;
  once the project turns it on, it is checked and fails closed.

The static stage (``stage="static_preflight"``) implements only facts
inspectable from generated files, selected services, filesystem metadata, and
registered neutral declarations; it never contacts a container backend or a
network service. The live stage (``live=True``, ``stage="runtime_attestation"``)
adds observations of what the project turned on: the identity provider's JWKS
and the managed grants on each selected backend. It never imports provider
packages directly and never mutates files or policy.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from phlo.config.layout import env_secrets_path
from phlo.config.project_file import project_file_names, settings_or_empty
from phlo.config.project_secrets import encrypted_secrets_path, project_env_layers
from phlo.infrastructure.sign_in import authentication_env
from phlo.logging_context import get_logger
from phlo.yaml_reader import load_yaml

# ---------------------------------------------------------------------------
# Closed vocabulary
# ---------------------------------------------------------------------------


class ProductionReadinessState(StrEnum):
    """Closed readiness state vocabulary."""

    PASSED = "passed"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    NOT_APPLICABLE = "not_applicable"
    NOT_ENABLED = "not_enabled"


class ProductionReadinessCheckId(StrEnum):
    """Closed set of production readiness check identifiers."""

    ENV_PRODUCTION = "env.production"
    COMPOSE_NON_DEV = "compose.non_dev"
    HTTP_AUTHORIZATION_REQUIRED = "http.authorization_required"
    AUTHN_PROVIDER = "authn.provider"
    AUTHZ_BACKEND = "authz.backend"
    TLS_EXTERNAL_ENDPOINT = "tls.external_endpoint"
    OIDC_ISSUER_AUDIENCE_JWKS = "oidc.issuer_audience_jwks"
    IDENTITY_WORKLOAD_API = "identity.workload.api"
    IDENTITY_WORKLOAD_ORCHESTRATION = "identity.workload.orchestration"
    IDENTITY_WORKLOAD_QUERY = "identity.workload.query"
    IDENTITY_WORKLOAD_CATALOG = "identity.workload.catalog"
    IDENTITY_WORKLOAD_MAINTENANCE = "identity.workload.maintenance"
    AUDIT_KEY_BACKEND = "audit.key_backend"
    POLICY_COMPILED_VERIFICATION = "policy.compiled_verification"
    SECRETS_NO_BUNDLED_SHARED = "secrets.no_bundled_shared"
    SECRETS_ENV_LOCAL_0600 = "secrets.env_local_0600"
    NETWORK_PROTECTED_PORTS = "network.protected_ports"
    BACKEND_READINESS = "backend.readiness"


class ProductionReadinessReasonCode(StrEnum):
    """Closed set of reasons a readiness check did not pass (ADR 0047 §7.3)."""

    OK = "ok"
    NOT_APPLICABLE = "not_applicable"
    NOT_ENABLED = "not_enabled"
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"
    NOT_PRODUCTION = "not_production"
    DEV_COMPOSE = "dev_compose"
    AUTH_BYPASS_IN_PRODUCTION = "auth_bypass_in_production"
    AUTHN_MISSING = "authn_missing"
    AUTHN_PARTIAL = "authn_partial"
    AUTHN_DEV_ONLY = "authn_dev_only"
    AUTHZ_MISSING = "authz_missing"
    AUTHZ_NOT_REGISTERED = "authz_not_registered"
    TLS_NOT_REPRESENTED = "tls_not_represented"
    OIDC_MISSING = "oidc_missing"
    OIDC_NO_VERIFICATION_MATERIAL = "oidc_no_verification_material"
    AUDIT_KEY_MISSING = "audit_key_missing"
    POLICY_UNLOADABLE = "policy_unloadable"
    POLICY_MISSING = "policy_missing"
    CREDENTIALS_BUNDLED_OR_SHARED = "credentials_bundled_or_shared"
    SECRET_MODE_PERMISSIVE = "secret_mode_permissive"
    SECRET_MISSING = "secret_missing"
    PROTECTED_PORTS_EXPOSED = "protected_ports_exposed"
    BACKEND_READINESS_BLOCKED = "backend_readiness_blocked"


# Backends the production profile removes from public host interfaces.
_PROTECTED_SERVICES = frozenset({"postgres", "minio", "nessie", "trino"})

# Password defaults that are rejected in production (mirrors
# phlo.cli.commands.services.init and phlo.plugins.compose.generator).
_ALLOW_DEFAULT_CREDENTIALS_ENV = "PHLO_ALLOW_DEFAULT_CREDENTIALS"
_PRODUCTION_PASSWORD_DEFAULTS = {
    "POSTGRES_PASSWORD": "phlo",
    "MINIO_ROOT_PASSWORD": "minio123",
}

logger = get_logger(__name__)

# Authentication provider environment keys (capabilities/authentication.py).
_PHLO_ENVIRONMENT_ENV = "PHLO_ENVIRONMENT"
_AUTH_DEV_MODE_ENV = "PHLO_AUTH_DEV_MODE"
_AUTHORIZATION_MODE_ENV = "PHLO_AUTHORIZATION_MODE"
_AUTH_JWT_SECRET_ENV = "PHLO_AUTH_JWT_SECRET"
_AUTH_JWT_ISSUER_ENV = "PHLO_AUTH_JWT_ISSUER"
_AUTH_JWT_AUDIENCE_ENV = "PHLO_AUTH_JWT_AUDIENCE"
_AUTH_JWT_JWKS_URL_ENV = "PHLO_AUTH_JWT_JWKS_URL"
_AUTHENTICATION_PROVIDER_ENV = "PHLO_AUTHENTICATION_PROVIDER"
_AUTH_SERVICE_TOKENS_ENV = "PHLO_AUTH_SERVICE_TOKENS"
_AUTH_PROXY_PREFIX = "PHLO_AUTH_PROXY_"
# The Compose volume TLS certificates are installed into (phlo.plugins.compose.tls).
_TLS_VOLUME = "phlo-tls"
_AUTH_STATIC_PREFIX = "PHLO_AUTH_STATIC_"

# Compliance HMAC key environment keys (phlo.compliance).
_AUDIT_HMAC_KEY_ENV = "PHLO_AUDIT_HMAC_KEY"
_SIGNATURE_HMAC_KEY_ENV = "PHLO_SIGNATURE_HMAC_KEY"

# Workload identities: evaluated from the neutral reference matrix (ADR 0047
# §7.1). Grant/audit/drift observations are deferred to a later stage; the
# reference-level facts are checked here.
_WORKLOAD_CHECK_BY_NAME: dict[str, ProductionReadinessCheckId] = {
    "api": ProductionReadinessCheckId.IDENTITY_WORKLOAD_API,
    "orchestration": ProductionReadinessCheckId.IDENTITY_WORKLOAD_ORCHESTRATION,
    "query": ProductionReadinessCheckId.IDENTITY_WORKLOAD_QUERY,
    "catalog": ProductionReadinessCheckId.IDENTITY_WORKLOAD_CATALOG,
    "maintenance": ProductionReadinessCheckId.IDENTITY_WORKLOAD_MAINTENANCE,
}


def _workload_identity_checks(effective_env: Mapping[str, str]) -> list[ProductionReadinessCheck]:
    from phlo.security.validation import _project_rbac_loader
    from phlo.security.workload_identities import (
        evaluate_workload_identity_bindings,
        evaluate_workload_identity_references,
    )

    try:
        rbac = _project_rbac_loader().load()
    except Exception:
        rbac = None
    unbound = evaluate_workload_identity_bindings(rbac, effective_env) if rbac else None

    checks: list[ProductionReadinessCheck] = []
    for evaluation in evaluate_workload_identity_references(effective_env):
        check_id = _WORKLOAD_CHECK_BY_NAME.get(evaluation.name)
        if check_id is None:
            continue
        if not evaluation.references_observed:
            # Separate least-privilege identities are opt-in: the workload uses
            # the stack's own service credentials until the user sets any of
            # its references, and from then on every reference is checked.
            checks.append(
                ProductionReadinessCheck(
                    id=check_id,
                    state=ProductionReadinessState.NOT_ENABLED,
                    message=(
                        f"{evaluation.name} workload uses the stack's service credentials "
                        "(a separate identity is opt-in)"
                    ),
                    remediation=evaluation.remediation(),
                    source="declared credential references",
                )
            )
            continue
        if evaluation.passed:
            if unbound is None:
                checks.append(
                    ProductionReadinessCheck(
                        id=check_id,
                        state=ProductionReadinessState.UNAVAILABLE,
                        message=(
                            f"{evaluation.name} workload identity references are distinct "
                            "and non-default; canonical subject bindings unobservable "
                            "(no loadable RBAC model)"
                        ),
                        remediation="Provide a loadable RBAC model so workload subject bindings can be verified.",
                        source="declared credential references",
                    )
                )
                continue
            unbound_refs = unbound.get(evaluation.name, ())
            if unbound_refs:
                checks.append(
                    ProductionReadinessCheck(
                        id=check_id,
                        state=ProductionReadinessState.FAILED,
                        message=(
                            f"{evaluation.name} workload identity has principals not "
                            f"bound to canonical subjects: {', '.join(sorted(unbound_refs))}"
                        ),
                        remediation="Bind each workload credential's principal to a canonical role under subjects in roles.yaml.",
                        source="canonical subject bindings",
                    )
                )
                continue
            checks.append(
                ProductionReadinessCheck(
                    id=check_id,
                    state=ProductionReadinessState.PASSED,
                    message=evaluation.message() + "; principals bound to canonical subjects",
                    remediation="",
                    source="declared credential references + canonical subject bindings",
                )
            )
        else:
            checks.append(
                ProductionReadinessCheck(
                    id=check_id,
                    state=ProductionReadinessState.FAILED,
                    message=evaluation.message(),
                    remediation=evaluation.remediation(),
                    source="declared credential references",
                )
            )
    return checks


# ---------------------------------------------------------------------------
# Report models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProductionReadinessCheck:
    """One readiness check result with a sanitized message."""

    id: ProductionReadinessCheckId
    state: ProductionReadinessState
    message: str
    remediation: str
    source: str
    reason_code: str = ""
    observation_time: str = ""
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id.value,
            "state": self.state.value,
            "message": self.message,
            "remediation": self.remediation,
            "source": self.source,
            "reason_code": self.reason_code,
            "observation_time": self.observation_time,
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class ProductionReadinessReport:
    """Stable, deterministic production readiness report (ADR 0047 §7.3)."""

    schema_version: str = "1"
    stage: str = "static_preflight"
    report_id: str = ""
    environment: str = "dev"
    generated_at: str = ""
    passed: bool = False
    services: tuple[str, ...] = ()
    digests: Mapping[str, str] = field(default_factory=dict)
    checks: tuple[ProductionReadinessCheck, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "stage": self.stage,
            "report_id": self.report_id,
            "environment": self.environment,
            "generated_at": self.generated_at,
            "passed": self.passed,
            "services": list(self.services),
            "digests": dict(self.digests),
            "checks": [check.to_dict() for check in self.checks],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=False)


# ---------------------------------------------------------------------------
# Small local readers (no CLI or provider imports)
# ---------------------------------------------------------------------------


def _project_config(project_root: Path) -> dict[str, Any]:
    """Load phlo.yaml as a plain mapping (never None)."""
    return settings_or_empty(project_root)


def load_effective_environment(phlo_dir: Path, project_root: Path) -> dict[str, str]:
    """Return the effective environment with standard Phlo precedence.

    Precedence, lowest to highest: legacy env files, overrides, secrets,
    ``phlo.yaml`` ``env:`` overrides, then the process environment.
    """
    env: dict[str, str] = {}
    for _, values in project_env_layers(phlo_dir):
        env.update(values)

    config = _project_config(project_root)
    env_overrides = config.get("env")
    if isinstance(env_overrides, dict):
        env.update({str(k): str(v) for k, v in env_overrides.items()})

    env.update(os.environ)
    return env


def _resolve_environment_value(environment: str | None, effective_env: dict[str, str]) -> str:
    """Resolve the effective production/dev environment label."""
    if environment and environment.strip():
        return environment.strip().lower()
    value = effective_env.get(_PHLO_ENVIRONMENT_ENV, "dev").strip().lower()
    return value or "dev"


# ---------------------------------------------------------------------------
# Check implementations (one per closed check ID, uniform context signature)
# ---------------------------------------------------------------------------

# Every builder receives the same keyword context and ignores what it does not
# need, which keeps composition uniform and ordering deterministic.
_CheckContext = Mapping[str, Any]


def _check_env_production(context: _CheckContext) -> ProductionReadinessCheck:
    source = "generated environment"
    environment = context["environment"]
    if environment == "production":
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.ENV_PRODUCTION,
            state=ProductionReadinessState.PASSED,
            message="production environment selected",
            remediation="",
            source=source,
        )
    return ProductionReadinessCheck(
        id=ProductionReadinessCheckId.ENV_PRODUCTION,
        state=ProductionReadinessState.FAILED,
        message=(
            f"not a production environment (effective environment is {environment!r}); "
            "set PHLO_ENVIRONMENT=production or run with --production"
        ),
        remediation="Select the production environment before starting the stack.",
        source=source,
    )


def _check_compose_non_dev(context: _CheckContext) -> ProductionReadinessCheck:
    source = "generated compose"
    compose_file: Path = context["compose_file"]
    try:
        header = compose_file.read_text().splitlines()[:10]
    except OSError as exc:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.COMPOSE_NON_DEV,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"cannot read {compose_file.name}: {exc}",
            remediation="Ensure the compose file is generated and readable.",
            source=source,
        )
    for line in header:
        if line.startswith("# Dev mode:"):
            mode = line.split(":", 1)[1].strip()
            if mode == "true":
                return ProductionReadinessCheck(
                    id=ProductionReadinessCheckId.COMPOSE_NON_DEV,
                    state=ProductionReadinessState.FAILED,
                    message="compose was generated in development mode",
                    remediation="Re-run `phlo services init --production` to regenerate without dev mode.",
                    source=source,
                )
            return ProductionReadinessCheck(
                id=ProductionReadinessCheckId.COMPOSE_NON_DEV,
                state=ProductionReadinessState.PASSED,
                message="compose was generated without dev mode",
                remediation="",
                source=source,
            )
    return ProductionReadinessCheck(
        id=ProductionReadinessCheckId.COMPOSE_NON_DEV,
        state=ProductionReadinessState.UNAVAILABLE,
        message="cannot determine the generated compose dev mode",
        remediation="Regenerate the compose file from `phlo services init` so its dev-mode header is present.",
        source=source,
    )


def _dev_auth_explicit(effective_env: Mapping[str, str]) -> bool:
    """Return whether the user explicitly enabled the development auth bypass."""
    return effective_env.get(_AUTH_DEV_MODE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _authorization_mode_value(context: _CheckContext) -> str:
    """Return the explicitly chosen authorization mode (env, then phlo.yaml), or ``""``."""
    effective_env = context["effective_env"]
    mode = effective_env.get(_AUTHORIZATION_MODE_ENV, "").strip().lower()
    if mode:
        return mode
    config = context.get("project_config") or {}
    candidates = [
        ((config.get("services") or {}).get("phlo-api") or {}).get("authorization"),
        (config.get("api") or {}).get("authorization"),
    ]
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("mode"), str):
            return candidate["mode"].strip().lower()
    return ""


def _explicit_auth_opt_out(context: _CheckContext) -> str:
    """Name the explicit choice that turns sign-in off, or ``""``.

    The choice is the development bypass (``PHLO_AUTH_DEV_MODE``, from the
    effective environment, the selected HTTP service's generated environment, or
    ``authentication:`` in phlo.yaml, where ``--no-auth`` records it) or an
    ``optional`` authorization mode.
    Neither is ever implied: both are set by the user.
    """
    if _dev_auth_explicit(context["effective_env"]):
        return f"{_AUTH_DEV_MODE_ENV} is enabled"
    for name, settings in sorted(_http_api_services(context).items()):
        if _truthy(settings.get(_AUTH_DEV_MODE_ENV, "")):
            return f"{_AUTH_DEV_MODE_ENV} is enabled for {name} (no sign-in)"
    if _authorization_mode_value(context) == "optional":
        return f"{_AUTHORIZATION_MODE_ENV} is 'optional'"
    return ""


def _truthy(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _compose_value(value: object, env: Mapping[str, str]) -> str:
    """Return what Compose resolves for ``${VAR}``, ``${VAR:-default}`` or ``${VAR-default}``.

    The project's effective environment is what Compose interpolates from, so a
    variable set there wins over the default.
    """
    text = "" if value is None else str(value)
    if not (text.startswith("${") and text.endswith("}")):
        return text
    inner = text[2:-1]
    if ":-" in inner:
        name, default = inner.split(":-", 1)
        return env.get(name) or default
    if "-" in inner:
        name, default = inner.split("-", 1)
        return env.get(name, default)
    return env.get(inner, "")


def _service_environment(
    config: Mapping[str, Any], env: Mapping[str, str] | None = None
) -> dict[str, str]:
    env = env or {}
    environment = config.get("environment") or {}
    if isinstance(environment, Mapping):
        return {str(key): _compose_value(value, env) for key, value in environment.items()}
    values: dict[str, str] = {}
    if isinstance(environment, list):
        for item in environment:
            key, _, value = str(item).partition("=")
            values[key] = _compose_value(value, env)
    return values


def _compose_services(context: _CheckContext) -> dict[str, Mapping[str, Any]]:
    """Selected services of the generated compose (all of them when none are named)."""
    compose = context.get("compose")
    services = compose.get("services") if isinstance(compose, Mapping) else None
    if not isinstance(services, Mapping):
        return {}
    selected = set(context.get("service_names") or ())
    return {
        str(name): config
        for name, config in services.items()
        if isinstance(config, Mapping) and (not selected or name in selected)
    }


def _http_api_services(context: _CheckContext) -> dict[str, dict[str, str]]:
    """Selected services that enforce Phlo HTTP authorization.

    A service is one when its generated environment declares
    ``PHLO_AUTHORIZATION_MODE``; the service definition, not a name list here,
    says so.
    """
    return {
        name: environment
        for name, config in _compose_services(context).items()
        if _AUTHORIZATION_MODE_ENV
        in (environment := _service_environment(config, context["effective_env"]))
    }


def _sign_in(context: _CheckContext) -> tuple[str, str]:
    """Return whether sign-in is ``not_applicable``, ``off`` or ``on``, and why.

    Sign-in is on when a selected service enforces HTTP authorization and the
    user has not turned it off: production resolves an unset mode to
    ``required`` (ADR 0047), so those services refuse every request until a
    verified provider is configured.
    """
    services = _http_api_services(context)
    if not services:
        return "not_applicable", "no selected service serves the Phlo HTTP API"
    opt_out = _explicit_auth_opt_out(context)
    if opt_out:
        return "off", opt_out
    return "on", ", ".join(sorted(services))


def _sign_in_off_check(
    check_id: ProductionReadinessCheckId, choice: str, source: str
) -> ProductionReadinessCheck:
    """Build the result for sign-in the user turned off."""
    message = (
        f"WARNING: sign-in is off ({choice}); anyone who can reach the Phlo API "
        "and web UIs uses them with admin rights"
    )
    logger.warning(
        "production_readiness_auth_opted_out",
        check=check_id.value,
        choice=choice,
        message=message,
    )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.NOT_ENABLED,
        message=message,
        remediation=(
            "To require sign-in, configure your identity provider (PHLO_AUTH_JWT_ISSUER, "
            f"PHLO_AUTH_JWT_AUDIENCE, PHLO_AUTH_JWT_JWKS_URL) and unset {_AUTH_DEV_MODE_ENV} / "
            f"set {_AUTHORIZATION_MODE_ENV}=required."
        ),
        source=source,
    )


def _sign_in_not_applicable(
    check_id: ProductionReadinessCheckId, reason: str, source: str
) -> ProductionReadinessCheck:
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.NOT_APPLICABLE,
        message=reason,
        remediation="",
        source=source,
    )


def _service_token_provider(effective_env: Mapping[str, str]) -> tuple[bool, str]:
    """Return whether service-token sign-in is chosen, and why it is broken if it is.

    Service tokens are a verified provider for machine clients: phlo-api
    accepts only tokens listed in PHLO_AUTH_SERVICE_TOKENS, each bound to an
    explicit subject, and refuses everything else.
    """
    provider = effective_env.get(_AUTHENTICATION_PROVIDER_ENV, "").strip().lower()
    if provider != "service_token":
        return False, ""
    raw = effective_env.get(_AUTH_SERVICE_TOKENS_ENV, "").strip()
    if not raw:
        return True, f"{_AUTH_SERVICE_TOKENS_ENV} is not set"
    try:
        tokens = json.loads(raw)
    except json.JSONDecodeError:
        return True, f"{_AUTH_SERVICE_TOKENS_ENV} is not valid JSON"
    if not isinstance(tokens, dict):
        return True, f"{_AUTH_SERVICE_TOKENS_ENV} must be a JSON object"
    for data in tokens.values():
        subject = data.get("subject") if isinstance(data, dict) else None
        if not isinstance(subject, str) or not subject.strip():
            return True, f"every {_AUTH_SERVICE_TOKENS_ENV} entry needs an explicit subject"
    return True, ""


def _oidc_configured(effective_env: Mapping[str, str]) -> bool:
    return all(
        effective_env.get(name, "").strip()
        for name in (_AUTH_JWT_ISSUER_ENV, _AUTH_JWT_AUDIENCE_ENV, _AUTH_JWT_JWKS_URL_ENV)
    )


def _check_http_authorization_required(context: _CheckContext) -> ProductionReadinessCheck:
    source = "effective environment"
    check_id = ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED
    environment = context["environment"]
    effective_env = context["effective_env"]
    if environment != "production":
        return _sign_in_not_applicable(
            check_id, "authorization enforcement is a production requirement only", source
        )
    state, reason = _sign_in(context)
    if state == "not_applicable":
        return _sign_in_not_applicable(check_id, reason, source)
    if state == "off":
        return _sign_in_off_check(check_id, reason, source)
    service_tokens, service_token_error = _service_token_provider(effective_env)
    if _oidc_configured(effective_env) or (service_tokens and not service_token_error):
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message=f"sign-in is required on {reason} and a verified provider is configured",
            remediation="",
            source=source,
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.FAILED,
        message=(
            f"sign-in is required on {reason} (the production default) but no verified "
            "provider is configured, so every request would be refused"
        ),
        remediation=(
            "Configure your identity provider (PHLO_AUTH_JWT_ISSUER, PHLO_AUTH_JWT_AUDIENCE, "
            "PHLO_AUTH_JWT_JWKS_URL), or choose no sign-in with "
            "`phlo services init --production --no-auth --force` "
            f"(or {_AUTHORIZATION_MODE_ENV}=optional)."
        ),
        source=source,
    )


def _check_authn_provider(context: _CheckContext) -> ProductionReadinessCheck:
    source = "effective environment"
    check_id = ProductionReadinessCheckId.AUTHN_PROVIDER
    effective_env = context["effective_env"]
    issuer = effective_env.get(_AUTH_JWT_ISSUER_ENV, "")
    audience = effective_env.get(_AUTH_JWT_AUDIENCE_ENV, "")
    jwks_url = effective_env.get(_AUTH_JWT_JWKS_URL_ENV, "")
    configured = [bool(issuer), bool(audience), bool(jwks_url)]
    if any(configured) and not all(configured):
        # A half-configured provider is broken whatever the sign-in choice.
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message=(
                "the JWT/OIDC authentication provider is partially configured; "
                "issuer, audience, and JWKS URL must all be set"
            ),
            remediation=f"Set {_AUTH_JWT_ISSUER_ENV}, {_AUTH_JWT_AUDIENCE_ENV}, and {_AUTH_JWT_JWKS_URL_ENV} together.",
            source=source,
        )
    state, reason = _sign_in(context)
    if all(configured):
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message="a verified OIDC/JWKS authentication provider is configured",
            remediation="",
            source=source,
        )
    service_tokens, service_token_error = _service_token_provider(effective_env)
    if service_tokens:
        # The chosen provider is broken whatever the sign-in choice.
        if service_token_error:
            return ProductionReadinessCheck(
                id=check_id,
                state=ProductionReadinessState.FAILED,
                message=f"service-token authentication is chosen but {service_token_error}",
                remediation=(
                    f"Set {_AUTH_SERVICE_TOKENS_ENV} to a JSON object mapping each token to "
                    'an explicit subject, e.g. {"<token>": {"subject": "svc:etl"}}.'
                ),
                source=source,
            )
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message=(
                "service-token authentication is configured: only listed machine "
                "clients are accepted (no human sign-in)"
            ),
            remediation="",
            source=source,
        )
    if state == "not_applicable":
        return _sign_in_not_applicable(check_id, reason, source)
    if state == "off":
        return _sign_in_off_check(check_id, reason, source)
    proxy_only = any(
        key.startswith(_AUTH_PROXY_PREFIX) and bool(value) for key, value in effective_env.items()
    )
    static_only = any(
        key.startswith(_AUTH_STATIC_PREFIX) and bool(value) for key, value in effective_env.items()
    )
    message = (
        "only development proxy/static authentication is configured"
        if proxy_only or static_only
        else "no production authentication provider is configured"
    )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.FAILED,
        message=f"sign-in is required on {reason}, but {message}",
        remediation=(
            "Configure the verified JWT provider (issuer, audience, and JWKS URL), or choose "
            f"no sign-in ({_AUTHORIZATION_MODE_ENV}=optional or `--no-auth`)."
        ),
        source=source,
    )


def _check_authz_backend(context: _CheckContext) -> ProductionReadinessCheck:
    source = "registered authorization configuration"
    check_id = ProductionReadinessCheckId.AUTHZ_BACKEND
    from phlo.capabilities.resolver import resolve_capability
    from phlo.config.project import get_configured_authorization_backend_name

    try:
        backend_name = get_configured_authorization_backend_name() or ""
    except ValueError as exc:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message=str(exc),
            remediation="Make PHLO_AUTHORIZATION_BACKEND and phlo.yaml name the same backend.",
            source=source,
        )
    if backend_name:
        # A named backend is the user's choice: it must exist.
        if resolve_capability("authorization_policy_backend", backend_name) is None:
            return ProductionReadinessCheck(
                id=check_id,
                state=ProductionReadinessState.FAILED,
                message=f"authorization backend {backend_name!r} is not registered",
                remediation="Install or enable the configured authorization backend.",
                source=source,
            )
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message=f"authorization backend {backend_name!r} is configured and registered",
            remediation="",
            source=source,
        )
    state, reason = _sign_in(context)
    if state == "not_applicable":
        return _sign_in_not_applicable(check_id, reason, source)
    if state == "off":
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.NOT_ENABLED,
            message=f"no authorization backend: sign-in is off ({reason})",
            remediation="",
            source=source,
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.PASSED,
        message=(
            "the built-in authorization backend enforces the project RBAC policy "
            "(checked by policy.compiled_verification)"
        ),
        remediation="",
        source=source,
    )


def _check_tls_external_endpoint(context: _CheckContext) -> ProductionReadinessCheck:
    source = "generated compose"
    check_id = ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT
    if context.get("compose") is None:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"cannot read {Path(context['compose_file']).name}: {context.get('compose_error')}",
            remediation="Ensure the compose file is generated and readable.",
            source=source,
        )
    tls_evidence: list[str] = []
    for name, config in _compose_services(context).items():
        labels = config.get("labels") or {}
        if isinstance(labels, dict) and any(
            str(key).endswith("tls") or "tls" in str(value) for key, value in labels.items()
        ):
            tls_evidence.append(name)
        ports = config.get("ports") or []
        if isinstance(ports, list) and any("443" in str(port) for port in ports):
            tls_evidence.append(name)
    if _internal_tls_enabled(context):
        return _check_internal_tls_certificates(context, sorted(set(tls_evidence)))
    if tls_evidence:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message=f"TLS endpoint represented for: {', '.join(sorted(set(tls_evidence)))}",
            remediation="",
            source=source,
            details={"services": sorted(set(tls_evidence))},
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.NOT_ENABLED,
        message=(
            "WARNING: TLS is off in the generated stack; terminate TLS at your own ingress, "
            "or turn it on inside the stack"
        ),
        remediation="Run `phlo services init --production --tls --force`, or put a TLS ingress in front.",
        source=source,
    )


def _internal_tls_enabled(context: _CheckContext) -> bool:
    from phlo.config.tls import TLS_ENABLED_ENV, project_tls_enabled

    return project_tls_enabled(context.get("project_config") or {}) or _truthy(
        context["effective_env"].get(TLS_ENABLED_ENV, "")
    )


def _check_internal_tls_certificates(
    context: _CheckContext, edge_services: list[str]
) -> ProductionReadinessCheck:
    """Verify the opt-in internal TLS certificates: CA present, leaves signed by it, unexpired."""
    from cryptography import x509

    check_id = ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT
    source = "TLS certificates"
    certs_dir = Path(context["phlo_dir"]) / "certs"
    now = datetime.now(UTC)
    remediation = "Reissue the certificates with `phlo services init --production --tls --force`."

    def _failed(message: str) -> ProductionReadinessCheck:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message=f"TLS is on but {message}",
            remediation=remediation,
            source=source,
        )

    try:
        ca = x509.load_pem_x509_certificate((certs_dir / "ca.crt").read_bytes())
    except (OSError, ValueError) as exc:
        return _failed(f"the stack CA cannot be read from {certs_dir.name}/ca.crt: {exc}")
    if ca.not_valid_after_utc <= now:
        return _failed("the stack CA has expired")
    services = _compose_services(context)
    selected = set(services)
    checked: list[str] = []
    # A service that serves TLS mounts its own certificate directory from the
    # TLS volume (the client directory is shared, so it never matches a name).
    missing = sorted(
        name
        for name, config in services.items()
        if _mounts_own_certificate(name, config) and not (certs_dir / name / "server.crt").is_file()
    )
    if missing:
        return _failed(f"certificates are missing under .phlo/certs for: {', '.join(missing)}")
    for leaf_path in sorted(certs_dir.glob("*/server.crt")):
        service = leaf_path.parent.name
        if selected and service not in selected:
            continue
        try:
            leaf = x509.load_pem_x509_certificate(leaf_path.read_bytes())
            leaf.verify_directly_issued_by(ca)
        except (OSError, ValueError, TypeError) as exc:
            return _failed(f"the {service} certificate is not issued by the stack CA: {exc}")
        except Exception as exc:  # InvalidSignature carries no message
            return _failed(
                f"the {service} certificate signature does not verify ({type(exc).__name__})"
            )
        if leaf.not_valid_after_utc <= now:
            return _failed(f"the {service} certificate has expired")
        checked.append(service)
    if not checked:
        return _failed("no selected service has a certificate under .phlo/certs")
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.PASSED,
        message=(
            "TLS is on: certificates for "
            + ", ".join(checked)
            + " are issued by the stack CA and unexpired"
        ),
        remediation="",
        source=source,
        details={"services": checked, "edge": edge_services},
    )


def _mounts_own_certificate(name: str, config: Mapping[str, Any]) -> bool:
    """True when a Compose service mounts the TLS volume's directory named after it."""
    volumes = config.get("volumes")
    if not isinstance(volumes, list):
        return False
    for volume in volumes:
        if not isinstance(volume, Mapping) or volume.get("source") != _TLS_VOLUME:
            continue
        options = volume.get("volume")
        if isinstance(options, Mapping) and options.get("subpath") == name:
            return True
    return False


def _check_oidc_issuer_audience_jwks(context: _CheckContext) -> ProductionReadinessCheck:
    source = "effective environment"
    check_id = ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS
    effective_env = context["effective_env"]
    issuer = effective_env.get(_AUTH_JWT_ISSUER_ENV, "").strip()
    audience = effective_env.get(_AUTH_JWT_AUDIENCE_ENV, "").strip()
    jwks_url = effective_env.get(_AUTH_JWT_JWKS_URL_ENV, "").strip()
    if issuer and audience and jwks_url:
        if context.get("live"):
            return _observe_jwks(context, jwks_url)
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message="OIDC issuer, audience, and verification material are configured",
            remediation="",
            source=source,
        )
    state, reason = _sign_in(context)
    if not (issuer or audience or jwks_url):
        if state == "not_applicable":
            return _sign_in_not_applicable(check_id, reason, source)
        if state == "off":
            return _sign_in_off_check(check_id, reason, source)
        if _service_token_provider(effective_env)[0]:
            return ProductionReadinessCheck(
                id=check_id,
                state=ProductionReadinessState.NOT_ENABLED,
                message="sign-in uses service tokens, so no OIDC provider is configured",
                remediation="",
                source=source,
            )
    if not issuer or not audience:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message="OIDC issuer and audience are not both configured",
            remediation=f"Set {_AUTH_JWT_ISSUER_ENV} and {_AUTH_JWT_AUDIENCE_ENV}.",
            source=source,
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.FAILED,
        message="OIDC JWKS verification URL is not configured",
        remediation=f"Set {_AUTH_JWT_JWKS_URL_ENV}.",
        source=source,
    )


def _observe_jwks(context: _CheckContext, jwks_url: str) -> ProductionReadinessCheck:
    """Fetch the identity provider's JWKS and require at least one signing key."""
    import httpx

    check_id = ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS
    source = "identity provider JWKS"
    ca_file = context["effective_env"].get("PHLO_AUTH_JWT_CA_FILE", "").strip()
    try:
        response = httpx.get(jwks_url, timeout=10.0, verify=ca_file or True)
        response.raise_for_status()
        keys = response.json().get("keys")
    except (httpx.HTTPError, ValueError, AttributeError, OSError) as exc:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"the identity provider's JWKS could not be fetched ({type(exc).__name__})",
            remediation=f"Make {_AUTH_JWT_JWKS_URL_ENV} reachable from this host and serve a JSON key set.",
            source=source,
        )
    if not isinstance(keys, list) or not keys:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message="the identity provider's JWKS has no keys, so no token can be verified",
            remediation="Point PHLO_AUTH_JWT_JWKS_URL at the provider's signing key set.",
            source=source,
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.PASSED,
        message=f"the identity provider's JWKS serves {len(keys)} signing key(s)",
        remediation="",
        source=source,
        details={"keys": len(keys)},
    )


def _check_audit_key_backend(context: _CheckContext) -> ProductionReadinessCheck:
    """Check audit sealing keys only once audit is turned on.

    Audit is opt-in: ``api.audit: true`` in phlo.yaml or regulated mode turns
    it on. ``phlo services init`` generates both keys for every project, so a
    key being present does not mean audit is on.
    """
    source = "effective environment"
    check_id = ProductionReadinessCheckId.AUDIT_KEY_BACKEND
    effective_env = context["effective_env"]
    audit_key = effective_env.get(_AUDIT_HMAC_KEY_ENV, "").strip()
    signature_key = effective_env.get(_SIGNATURE_HMAC_KEY_ENV, "").strip()
    project_config = context.get("project_config") or {}
    regulated_env = effective_env.get("PHLO_REGULATED", "").strip()
    regulated = _truthy(regulated_env) if regulated_env else project_config.get("regulated") is True
    api = project_config.get("api")
    api_audit = isinstance(api, dict) and api.get("audit") is True
    if not (regulated or api_audit):
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.NOT_ENABLED,
            message="API audit is off (opt-in, and required by regulated mode)",
            remediation="Set api.audit: true in phlo.yaml to record durable, signed API audit.",
            source=source,
        )
    if audit_key and signature_key:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message="audit and signature HMAC keys are configured",
            remediation="",
            source=source,
        )
    missing = [
        name
        for name, value in (
            (_AUDIT_HMAC_KEY_ENV, audit_key),
            (_SIGNATURE_HMAC_KEY_ENV, signature_key),
        )
        if not value
    ]
    why = "regulated mode is on" if regulated else "api.audit is on"
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.FAILED,
        message=f"{why} but audit HMAC keys are not configured: {', '.join(missing)}",
        remediation="Run phlo services init to generate PHLO_AUDIT_HMAC_KEY and PHLO_SIGNATURE_HMAC_KEY.",
        source=source,
    )


def _check_policy_compiled_verification(context: _CheckContext) -> ProductionReadinessCheck:
    """Verify the project RBAC policy, when there is one, is loadable; read-only.

    An RBAC policy is opt-in, except that sign-in needs one: with sign-in on and
    no policy, the built-in backend refuses every request.
    """
    source = "local RBAC policy"
    check_id = ProductionReadinessCheckId.POLICY_COMPILED_VERIFICATION
    from phlo.security.validation import _project_rbac_loader

    try:
        rbac = _project_rbac_loader().load()
    except FileNotFoundError:
        rbac = None
    except Exception as exc:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message=f"compiled RBAC policy cannot be loaded: {exc}",
            remediation="Repair the RBAC configuration so it loads and compiles.",
            source=source,
        )
    if rbac:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message="compiled RBAC policy loads; backend grants are compared by backend.readiness",
            remediation="",
            source=source,
        )
    state, reason = _sign_in(context)
    if state == "on":
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message=f"sign-in is required on {reason} but there is no RBAC policy, so every request would be refused",
            remediation="Declare roles and policies in access/ (roles.yaml, policies.yaml).",
            source=source,
        )
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.NOT_ENABLED,
        message="no RBAC policy (opt-in): access/roles.yaml is absent",
        remediation="",
        source=source,
    )


def _check_secrets_no_bundled_shared(context: _CheckContext) -> ProductionReadinessCheck:
    source = "effective environment"
    effective_env = context["effective_env"]
    invalid: list[str] = []

    # User names are identifiers, not secrets (as in `phlo services init`).
    supplied_passwords: list[str] = []
    for variable, default in _PRODUCTION_PASSWORD_DEFAULTS.items():
        value = effective_env.get(variable, "")
        if value and value.strip() and value.strip() != default:
            supplied_passwords.append(value)
        elif value:
            invalid.append(variable)

    if len(set(supplied_passwords)) != len(supplied_passwords):
        invalid.extend(sorted(_PRODUCTION_PASSWORD_DEFAULTS))

    if invalid:
        variables = sorted(set(invalid))
        if effective_env.get(_ALLOW_DEFAULT_CREDENTIALS_ENV, "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        ):
            message = (
                f"WARNING: bundled or shared production credentials present: "
                f"{', '.join(variables)} ({_ALLOW_DEFAULT_CREDENTIALS_ENV} is set; explicit "
                "opt-out); anyone who knows the published defaults can sign in"
            )
            logger.warning("production_readiness_default_credentials_allowed", variables=variables)
            return ProductionReadinessCheck(
                id=ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED,
                state=ProductionReadinessState.PASSED,
                message=message,
                remediation="Set non-default, independent passwords and unset "
                f"{_ALLOW_DEFAULT_CREDENTIALS_ENV}.",
                source=source,
                details={"variables": variables},
            )
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED,
            state=ProductionReadinessState.FAILED,
            message=f"bundled or shared production credentials present: {', '.join(variables)}",
            remediation=(
                "Set non-default, independent passwords, or accept them with "
                f"`phlo services init --production --allow-default-credentials` "
                f"({_ALLOW_DEFAULT_CREDENTIALS_ENV}=true)."
            ),
            source=source,
            details={"variables": variables},
        )
    return ProductionReadinessCheck(
        id=ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED,
        state=ProductionReadinessState.PASSED,
        message="no bundled or shared production credentials present",
        remediation="",
        source=source,
    )


def _secrets_in_secret_manager(phlo_dir: Path) -> bool:
    from phlo.config.project_secrets import ProjectSecretsError, provider_settings

    try:
        return provider_settings(phlo_dir) is not None
    except ProjectSecretsError:
        return False


def _check_secrets_env_local_0600(context: _CheckContext) -> ProductionReadinessCheck:
    source = "filesystem metadata"
    phlo_dir: Path = context["phlo_dir"]
    env_local = env_secrets_path(phlo_dir)
    encrypted = encrypted_secrets_path(phlo_dir)
    if _secrets_in_secret_manager(phlo_dir) and not env_local.exists():
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.PASSED,
            message=(
                "secrets are held by the secret manager phlo.yaml names (secrets.provider); "
                "no plaintext secrets file exists"
            ),
            remediation="",
            source=source,
        )
    if encrypted.is_file() and not env_local.exists():
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.PASSED,
            message=(
                f"secrets are encrypted at rest in {encrypted.relative_to(phlo_dir)}; "
                "no plaintext secrets file exists"
            ),
            remediation="",
            source=source,
        )
    if os.name != "posix":
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.UNAVAILABLE,
            message="POSIX file-mode inspection is not supported on this platform",
            remediation="Verify restrictive permissions through the platform's native mechanism.",
            source=source,
        )
    try:
        st = env_local.stat()
    except FileNotFoundError:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"{env_local.relative_to(phlo_dir)} is not present; nothing to inspect",
            remediation="Generate the environment file with `phlo services init` before preflight.",
            source=source,
        )
    except OSError as exc:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"cannot stat {env_local.relative_to(phlo_dir)}: {exc}",
            remediation="Ensure the environment file is inspectable.",
            source=source,
        )
    mode = stat.S_IMODE(st.st_mode)
    if mode != 0o600:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
            state=ProductionReadinessState.FAILED,
            message=f"{env_local.relative_to(phlo_dir)} has mode {oct(mode)}; expected 0600",
            remediation=f"Re-run `phlo services init` or chmod 0600 {env_local}.",
            source=source,
        )
    return ProductionReadinessCheck(
        id=ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600,
        state=ProductionReadinessState.PASSED,
        message=f"{env_local.relative_to(phlo_dir)} owner and mode are 0600",
        remediation="",
        source=source,
    )


def _check_backend_readiness(context: _CheckContext) -> ProductionReadinessCheck:
    """Compose provider-owned backend readiness results (ADR 0047 §5, §7.2).

    Managed backend grants are opt-in: with no project RBAC policy there is
    nothing to compare. With one, every selected service whose provider
    registers a ``backend_readiness`` adapter is in scope (the adapter is the
    backend's declaration that it can enforce managed policy). The static
    stage requires the adapters; the live stage runs them, and a backend phlo
    has never synced grants to reports ``not_applicable`` rather than drift.
    """
    from phlo.capabilities.resolver import list_capabilities
    from phlo.security.validation import _project_rbac_loader

    source = "backend readiness capability registry"
    check_id = ProductionReadinessCheckId.BACKEND_READINESS
    try:
        rbac = _project_rbac_loader().load()
    except Exception:
        rbac = None
    if not rbac:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.NOT_ENABLED,
            message="no RBAC policy, so phlo manages no backend grants (opt-in)",
            remediation="",
            source=source,
        )
    selected = set(_compose_services(context))
    backends = sorted(
        name for name in list_capabilities("backend_readiness") if not selected or name in selected
    )
    if not backends:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.NOT_APPLICABLE,
            message="no selected service declares backend policy readiness",
            remediation="",
            source=source,
        )
    if not context.get("live"):
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.PASSED,
            message=(
                "readiness adapters are registered for "
                + ", ".join(backends)
                + "; managed grants are compared with `phlo services preflight --production --live`"
            ),
            remediation="",
            source=source,
            details={"backends": backends},
        )
    return _observe_backend_readiness(context, backends)


def _observe_backend_readiness(
    context: _CheckContext, backends: list[str]
) -> ProductionReadinessCheck:
    """Run each selected backend's readiness adapter against the live backend."""
    from phlo.capabilities.resolver import resolve_capability
    from phlo.security.backend_readiness import BackendReadinessState

    check_id = ProductionReadinessCheckId.BACKEND_READINESS
    results: dict[str, Any] = {}
    with _overlay_environment(context["effective_env"]):
        for name in backends:
            resolution = resolve_capability("backend_readiness", name)
            try:
                results[name] = resolution.provider.inspect() if resolution else None
            except Exception as exc:  # a provider defect must not pass
                results[name] = exc
    blocked: list[str] = []
    unavailable: list[str] = []
    verified: list[str] = []
    unmanaged: list[str] = []
    for name, result in results.items():
        if result is None or isinstance(result, Exception):
            blocked.append(f"{name}: {result or 'adapter missing'}")
        elif result.state is BackendReadinessState.PASSED:
            verified.append(name)
        elif result.state is BackendReadinessState.NOT_APPLICABLE:
            unmanaged.append(name)
        elif result.state is BackendReadinessState.UNAVAILABLE:
            unavailable.append(f"{name}: {result.message}")
        else:
            blocked.append(f"{name}: {result.message}")
    details = {"verified": verified, "unmanaged": unmanaged}
    if blocked:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.FAILED,
            message="backend readiness blocked: " + "; ".join(sorted(blocked + unavailable)),
            remediation="Run `phlo authz sync` to converge managed grants, then check again.",
            source="live backend observation",
            details=details,
        )
    if unavailable:
        return ProductionReadinessCheck(
            id=check_id,
            state=ProductionReadinessState.UNAVAILABLE,
            message="backend grants could not be observed: " + "; ".join(sorted(unavailable)),
            remediation="Run the live check from a host that can reach the backends (inside the stack network).",
            source="live backend observation",
            details=details,
        )
    parts = []
    if verified:
        parts.append("managed grants match the RBAC policy on " + ", ".join(verified))
    if unmanaged:
        parts.append("phlo manages no grants on " + ", ".join(unmanaged))
    return ProductionReadinessCheck(
        id=check_id,
        state=ProductionReadinessState.PASSED,
        message="; ".join(parts),
        remediation="",
        source="live backend observation",
        details=details,
    )


@contextmanager
def _overlay_environment(values: Mapping[str, str]) -> Generator[None, None, None]:
    """Expose the project's effective environment to provider adapters, then restore."""
    saved = dict(os.environ)
    os.environ.update({key: value for key, value in values.items() if key not in saved})
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _check_network_protected_ports(context: _CheckContext) -> ProductionReadinessCheck:
    source = "generated compose"
    compose_file: Path = context["compose_file"]
    try:
        compose = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
            state=ProductionReadinessState.UNAVAILABLE,
            message=f"cannot read {compose_file.name}: {exc}",
            remediation="Ensure the compose file is generated and readable.",
            source=source,
        )
    services = compose.get("services") if isinstance(compose, dict) else None
    if not isinstance(services, dict):
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
            state=ProductionReadinessState.NOT_APPLICABLE,
            message="compose declares no services",
            remediation="",
            source=source,
        )
    selected_protected = [name for name in services if name in _PROTECTED_SERVICES]
    if not selected_protected:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
            state=ProductionReadinessState.NOT_APPLICABLE,
            message="no protected backends are selected",
            remediation="",
            source=source,
        )
    exposed: list[str] = []
    loopback: list[str] = []
    for name in selected_protected:
        config = services.get(name)
        ports = config.get("ports") if isinstance(config, dict) else None
        if not isinstance(ports, list) or not ports:
            continue
        if all(_loopback_port(port) for port in ports):
            loopback.append(name)
        else:
            exposed.append(name)
    if exposed:
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
            state=ProductionReadinessState.FAILED,
            message=f"protected services publish host ports: {', '.join(sorted(exposed))}",
            remediation="Regenerate with `phlo services init --production` so protected backends are internal-only.",
            source=source,
            details={"services": sorted(exposed)},
        )
    if loopback:
        message = (
            "WARNING: protected services publish host ports on loopback only, so only "
            f"processes on this host can reach them: {', '.join(sorted(loopback))}"
        )
        logger.warning("production_readiness_loopback_ports", services=sorted(loopback))
        return ProductionReadinessCheck(
            id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
            state=ProductionReadinessState.PASSED,
            message=message,
            remediation=(
                "Regenerate with `phlo services init --production` to keep protected "
                "backends off the host entirely."
            ),
            source=source,
            details={"loopback_services": sorted(loopback)},
        )
    return ProductionReadinessCheck(
        id=ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS,
        state=ProductionReadinessState.PASSED,
        message="protected backends expose no host ports",
        remediation="",
        source=source,
    )


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]")


def _loopback_port(port: object) -> bool:
    """True when a Compose port entry binds only a loopback host address."""
    if isinstance(port, dict):
        host_ip = next((value for key, value in port.items() if key == "host_ip"), "")
        return str(host_ip or "").strip() in _LOOPBACK_HOSTS
    text = str(port).strip()
    return any(text.startswith(f"{host}:") for host in _LOOPBACK_HOSTS)


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------

# Required checks in deterministic report order. Deferred workload checks are
# appended after these so the closed vocabulary is always total.
_CHECK_BUILDERS: tuple[tuple[ProductionReadinessCheckId, Any], ...] = (
    (ProductionReadinessCheckId.ENV_PRODUCTION, _check_env_production),
    (ProductionReadinessCheckId.COMPOSE_NON_DEV, _check_compose_non_dev),
    (ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED, _check_http_authorization_required),
    (ProductionReadinessCheckId.AUTHN_PROVIDER, _check_authn_provider),
    (ProductionReadinessCheckId.AUTHZ_BACKEND, _check_authz_backend),
    (ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT, _check_tls_external_endpoint),
    (ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS, _check_oidc_issuer_audience_jwks),
    (ProductionReadinessCheckId.AUDIT_KEY_BACKEND, _check_audit_key_backend),
    (ProductionReadinessCheckId.POLICY_COMPILED_VERIFICATION, _check_policy_compiled_verification),
    (ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED, _check_secrets_no_bundled_shared),
    (ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600, _check_secrets_env_local_0600),
    (ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS, _check_network_protected_ports),
    (ProductionReadinessCheckId.BACKEND_READINESS, _check_backend_readiness),
)

_PASSING_STATES = frozenset(
    {
        ProductionReadinessState.PASSED,
        ProductionReadinessState.NOT_APPLICABLE,
        ProductionReadinessState.NOT_ENABLED,
    }
)

# The complete closed check-ID set; every ID must have a runner.
_ALL_CHECK_IDS = frozenset(check_id for check_id, _ in _CHECK_BUILDERS) | frozenset(
    _WORKLOAD_CHECK_BY_NAME.values()
)
assert len(_ALL_CHECK_IDS) == len(ProductionReadinessCheckId), "check vocabulary is not total"


def _derive_reason_code(check: ProductionReadinessCheck) -> str:
    """Map a check's state/id to the closed reason-code vocabulary (§7.3)."""
    if check.state is ProductionReadinessState.PASSED:
        return ProductionReadinessReasonCode.OK.value
    if check.state is ProductionReadinessState.NOT_APPLICABLE:
        return ProductionReadinessReasonCode.NOT_APPLICABLE.value
    if check.state is ProductionReadinessState.NOT_ENABLED:
        return ProductionReadinessReasonCode.NOT_ENABLED.value
    if check.state is ProductionReadinessState.UNAVAILABLE:
        return ProductionReadinessReasonCode.EVIDENCE_UNAVAILABLE.value

    failed_by_id: dict[ProductionReadinessCheckId, ProductionReadinessReasonCode] = {
        ProductionReadinessCheckId.ENV_PRODUCTION: ProductionReadinessReasonCode.NOT_PRODUCTION,
        ProductionReadinessCheckId.COMPOSE_NON_DEV: ProductionReadinessReasonCode.DEV_COMPOSE,
        ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED: (
            ProductionReadinessReasonCode.AUTH_BYPASS_IN_PRODUCTION
        ),
        ProductionReadinessCheckId.AUTHN_PROVIDER: ProductionReadinessReasonCode.AUTHN_MISSING,
        ProductionReadinessCheckId.AUTHZ_BACKEND: ProductionReadinessReasonCode.AUTHZ_MISSING,
        ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT: (
            ProductionReadinessReasonCode.TLS_NOT_REPRESENTED
        ),
        ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS: (
            ProductionReadinessReasonCode.OIDC_MISSING
        ),
        ProductionReadinessCheckId.AUDIT_KEY_BACKEND: ProductionReadinessReasonCode.AUDIT_KEY_MISSING,
        ProductionReadinessCheckId.POLICY_COMPILED_VERIFICATION: (
            ProductionReadinessReasonCode.POLICY_UNLOADABLE
        ),
        ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600: (
            ProductionReadinessReasonCode.SECRET_MODE_PERMISSIVE
        ),
        ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS: (
            ProductionReadinessReasonCode.PROTECTED_PORTS_EXPOSED
        ),
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_API: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_ORCHESTRATION: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_QUERY: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_CATALOG: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_MAINTENANCE: (
            ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED
        ),
        ProductionReadinessCheckId.BACKEND_READINESS: (
            ProductionReadinessReasonCode.BACKEND_READINESS_BLOCKED
        ),
    }
    return failed_by_id.get(check.id, ProductionReadinessReasonCode.EVIDENCE_UNAVAILABLE).value


def _sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _compute_digests(
    project_root: Path,
    phlo_dir: Path,
    service_names: tuple[str, ...],
) -> dict[str, str]:
    """Hash the exact inputs this report actually inspected (§7.3 digests)."""
    import importlib.metadata as metadata

    try:
        release = metadata.version("phlo")
    except metadata.PackageNotFoundError:
        release = "unknown"

    config_bytes = b"".join(
        (project_root / name).read_bytes()
        for name in project_file_names(project_root)
        if (project_root / name).is_file()
    )

    compose_file = phlo_dir / "docker-compose.yml"
    compose_bytes = compose_file.read_bytes() if compose_file.exists() else b""

    policy_bytes = b""
    try:
        from phlo.security.validation import _project_rbac_loader

        rbac = _project_rbac_loader().load()
        if rbac:
            policy_bytes = json.dumps(rbac, sort_keys=True, default=str).encode("utf-8")
    except Exception:
        policy_bytes = b""

    return {
        "release": release,
        "config": _sha256_hex(config_bytes),
        "compose": _sha256_hex(compose_bytes),
        "policy": _sha256_hex(policy_bytes),
        "services": _sha256_hex("\n".join(service_names).encode("utf-8")),
    }


def run_production_readiness(
    plan: Any,
    project_root: Path | str,
    environment: str | None = None,
    *,
    live: bool = False,
) -> ProductionReadinessReport:
    """Evaluate production readiness for a selected service set.

    ``plan`` is any object exposing ``phlo_dir``, ``compose_file``, and
    ``service_names`` (the CLI ``StartPreflightPlan`` satisfies this). The
    evaluation is read-only; the report is deterministic and secret-free.
    Only hardening the project turned on is checked; the rest is reported
    ``not_enabled``. ``live`` adds runtime observations of what is on (the
    identity provider's keys, managed backend grants) and reports the
    ``runtime_attestation`` stage. Callers discover capabilities first.
    """
    project_root = Path(project_root)
    phlo_dir = Path(plan.phlo_dir)
    compose_file = Path(plan.compose_file)
    service_names = tuple(sorted(plan.service_names))

    # A variable that is set wins over the same choice in phlo.yaml.
    effective_env = load_effective_environment(phlo_dir, project_root)
    for name, value in authentication_env(_project_config(project_root) or {}).items():
        effective_env[name] = effective_env.get(name, "").strip() or value
    environment = _resolve_environment_value(environment, effective_env)

    try:
        compose: Any = load_yaml(compose_file.read_text()) or {}
        compose_error = ""
    except (OSError, yaml.YAMLError) as exc:
        compose, compose_error = None, str(exc)

    context: dict[str, Any] = {
        "environment": environment,
        "effective_env": effective_env,
        "compose_file": compose_file,
        "compose": compose,
        "compose_error": compose_error,
        "service_names": service_names,
        "phlo_dir": phlo_dir,
        "project_config": _project_config(project_root),
        "live": live,
    }

    checks: list[ProductionReadinessCheck] = [builder(context) for _, builder in _CHECK_BUILDERS]
    checks.extend(_workload_identity_checks(effective_env))

    generated_at = datetime.now(UTC).isoformat()
    checks = [
        replace(
            check,
            observation_time=generated_at,
            reason_code=check.reason_code or _derive_reason_code(check),
        )
        for check in checks
    ]

    passed = all(check.state in _PASSING_STATES for check in checks)
    return ProductionReadinessReport(
        schema_version="1",
        stage="runtime_attestation" if live else "static_preflight",
        report_id=uuid4().hex,
        environment=environment,
        generated_at=generated_at,
        passed=passed,
        services=service_names,
        digests=_compute_digests(project_root, phlo_dir, service_names),
        checks=tuple(checks),
    )
