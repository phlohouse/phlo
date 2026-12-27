"""Authentication helpers for phlo-api.

This module provides authentication capability integration for FastAPI routes.
It bridges the phlo capabilities system with FastAPI request handling, enabling
flexible authentication through pluggable providers.

Key Functions:
    get_authentication_provider: Resolve the configured authentication provider.
    require_authentication_provider: Resolve provider or raise if unavailable.
    authenticate_request: Authenticate a FastAPI request.
    get_request_principal: Get the authenticated principal from a request.
    require_principal: Get principal or raise HTTP 401.

Environment Variables:
    PHLO_AUTHENTICATION_PROVIDER: Name of the authentication provider to use.
        Required when multiple providers are installed.

Example:
    Using authentication in a FastAPI route:

    .. code-block:: python

        from fastapi import Request
        from phlo_api.api.authentication import require_principal

        @app.get("/protected")
        async def protected_route(request: Request):
            principal = require_principal(request)
            return {"user": principal.subject}

"""

from __future__ import annotations

import json
from collections.abc import Collection
from contextvars import ContextVar
from dataclasses import replace
from hmac import compare_digest
from typing import Any

from fastapi import HTTPException, Request
from phlo.capabilities import (
    AuthenticatedSession,
    AuthenticationProvider,
    AuthPrincipal,
    AuthResult,
    RequestContext,
    list_capabilities,
    resolve_capability,
)
from phlo.config.process import get_process_settings
from phlo.identity.bridge import ROLE_IN_USE, checked_email
from phlo.infrastructure.config import get_configured_authentication_provider_name
from phlo.logging import get_logger
from phlo.security import is_regulated
from phlo.security.oidc_identity import OIDCVerificationUnavailable

from phlo_api.settings import api_readers
from phlo_api.settings import get_process_settings as get_api_process_settings

logger = get_logger(__name__)

# The one role that a caller wants to work in. Without it, all their roles count.
ROLE_HEADER = "x-phlo-role"
# The same for what a request does later, such as writing its audit record.
CURRENT_ROLE: ContextVar[str | None] = ContextVar("phlo_role_in_use", default=None)
# Who sent the request, for the same.
CURRENT_PRINCIPAL: ContextVar[AuthPrincipal | None] = ContextVar("phlo_principal", default=None)
_AUTHENTICATION_PROVIDER_ENV = "PHLO_AUTHENTICATION_PROVIDER"


def _configured_authentication_provider_name() -> str | None:
    """Resolve one provider name consistently with regulated validation."""
    try:
        return get_configured_authentication_provider_name()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def get_authentication_provider() -> AuthenticationProvider | None:
    """Resolve the authentication provider capability.

    Returns None if no provider is configured. Raises RuntimeError when the
    configured provider is not registered or multiple providers are installed
    without explicit selection.
    """
    provider_name = _configured_authentication_provider_name()
    result = resolve_capability("authentication_provider", provider_name)
    if provider_name and result is None:
        raise RuntimeError(
            f"Authentication provider {provider_name!r} is not registered. "
            f"Set {_AUTHENTICATION_PROVIDER_ENV} to a valid provider name."
        )

    if result is None:
        available_providers = list_capabilities("authentication_provider")
        if not available_providers:
            logger.debug("no_authentication_provider_configured")
            return None
        if provider_name is None and len(available_providers) > 1:
            raise RuntimeError(
                "Multiple authentication providers are registered. "
                f"Set {_AUTHENTICATION_PROVIDER_ENV} to one of: {', '.join(sorted(available_providers))}."
            )
        logger.debug("no_authentication_provider_configured")
        return None
    return result.provider


def require_authentication_provider() -> AuthenticationProvider:
    """Resolve the authentication provider or raise if not available."""
    provider = get_authentication_provider()
    if provider is None:
        raise RuntimeError("Authentication provider not configured")
    return provider


def create_request_context(request: Request) -> RequestContext:
    """Create a RequestContext from a FastAPI request.

    Extracts headers, cookies, query params, and connection metadata for use
    by authentication providers.
    """
    headers_dict: dict[str, str] = {}
    for key, value in request.headers.items():
        headers_dict[key.lower()] = value
    if "authorization" not in headers_dict:
        access_token = headers_dict.get("x-auth-request-access-token", "")
        if access_token and "\r" not in access_token and "\n" not in access_token:
            headers_dict["authorization"] = f"Bearer {access_token}"
    cookies_dict = dict(request.cookies)
    query_params_dict = dict(request.query_params)

    return RequestContext(
        headers=headers_dict,
        cookies=cookies_dict,
        query_params=query_params_dict,
        method=request.method,
        path=request.url.path,
        remote_addr=request.client.host if request.client else None,
    )


# Who vouches for a token of ``PHLO_API_TOKENS``.
API_TOKENS = "phlo-api-tokens"
# The group whose starting role covers a token's scope, the widest first.
_GROUP_OF_SCOPE = {
    "admin": "admin",
    "lakehouse:operate": "developers",
    "project:write": "developers",
    "lakehouse:read": "analysts",
}
# How a tool of the lakehouse signs in that reads tables through the API, such as Superset.
READER_TOKEN = "phlo-reader-token"

_AUTH_PRINCIPAL_CACHE_KEY = "_phlo_auth_principal"
_AUTH_RESULT_CACHE_KEY = "_phlo_auth_result"


def _in_role(request: Request, principal: AuthPrincipal | None) -> AuthPrincipal | None:
    """Mark the role that the caller chose to work in, which can only take rights away.

    What the sign-in service says under the same name does not count: the choice
    is the request's.
    """
    role = request.headers.get(ROLE_HEADER, "").strip()
    if principal is None or not (role or ROLE_IN_USE in principal.attributes):
        return principal
    attributes = {k: v for k, v in principal.attributes.items() if k != ROLE_IN_USE}
    if role:
        attributes[ROLE_IN_USE] = role
    return replace(principal, attributes=attributes)


def _result_in_role(request: Request, result: AuthResult) -> AuthResult:
    """Mark the chosen role on an authentication result and on its session."""
    principal = _in_role(request, result.principal)
    if principal is result.principal:
        return result
    session = result.session
    if session is not None:
        session = replace(session, principal=_in_role(request, session.principal))
    return replace(result, principal=principal, session=session)


def authenticate_request(request: Request) -> AuthResult:
    """Authenticate a request using the configured authentication provider.

    Results are cached in request.state so repeated calls within one request
    authenticate at most once.
    """
    if hasattr(request.state, _AUTH_RESULT_CACHE_KEY):
        return request.state[_AUTH_RESULT_CACHE_KEY]

    managed_account = _authenticate_own_token(request)
    if managed_account is not None:
        managed_account = _result_in_role(request, managed_account)
        request.state[_AUTH_RESULT_CACHE_KEY] = managed_account
        request.state[_AUTH_PRINCIPAL_CACHE_KEY] = managed_account.principal
        return managed_account

    provider = get_authentication_provider()
    if provider is None:
        result = AuthResult(
            authenticated=False,
            reason_code="provider_unavailable",
        )
        request.state[_AUTH_RESULT_CACHE_KEY] = result
        return result

    request_context = create_request_context(request)
    try:
        result = provider.authenticate(request_context)
    except OIDCVerificationUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": "service_unavailable", "reason": "oidc_verification_unavailable"},
        ) from exc
    result = _result_in_role(request, result)
    request.state[_AUTH_RESULT_CACHE_KEY] = result
    return result


def name_of(principal: AuthPrincipal | None) -> str | None:
    """What a person is called on the pages that tell others who did something."""
    return checked_email(principal) if principal is not None else None


def get_request_principal(request: Request) -> AuthPrincipal | None:
    """Get the authenticated principal from the request.

    Returns None when no provider is configured or authentication fails.
    Cached in request.state like authenticate_request().
    """
    if hasattr(request.state, _AUTH_PRINCIPAL_CACHE_KEY):
        return request.state[_AUTH_PRINCIPAL_CACHE_KEY]

    managed_account = _authenticate_own_token(request)
    if managed_account is not None:
        managed_account = _result_in_role(request, managed_account)
        request.state[_AUTH_RESULT_CACHE_KEY] = managed_account
        request.state[_AUTH_PRINCIPAL_CACHE_KEY] = managed_account.principal
        return managed_account.principal

    provider = get_authentication_provider()
    if provider is None:
        request.state[_AUTH_PRINCIPAL_CACHE_KEY] = None
        return None

    try:
        principal = provider.current_principal(create_request_context(request))
    except OIDCVerificationUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": "service_unavailable", "reason": "oidc_verification_unavailable"},
        ) from exc
    principal = _in_role(request, principal)
    request.state[_AUTH_PRINCIPAL_CACHE_KEY] = principal
    return principal


def _authenticate_own_token(request: Request) -> AuthResult | None:
    """Authenticate a token that Phlo itself knows, whatever the sign-in service is."""
    return (
        _authenticate_api_token(request)
        or _authenticate_reader(request)
        or _authenticate_managed_service_account(request)
    )


def bearer(request: Request) -> str:
    """The token that the request carries, or an empty text."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" else ""


def reader_named(token: str) -> str | None:
    """Which tool the token of ``PHLO_API_READER_<TOOL>`` belongs to, if any."""
    if not token or is_regulated():
        return None
    return next(
        (
            name
            for name, known in api_readers().items()
            if compare_digest(known.encode(), token.encode())
        ),
        None,
    )


def _authenticate_reader(request: Request) -> AuthResult | None:
    """Authenticate a tool that reads tables here, under its own name and for nothing else."""
    name = reader_named(bearer(request))
    return None if name is None else _of_token(name, ("lakehouse:read",), READER_TOKEN)


def _authenticate_api_token(request: Request) -> AuthResult | None:
    """Authenticate one of the tokens in ``PHLO_API_TOKENS``.

    Its scopes say what it may do at most. Its subject has the roles that the
    project gives it, or else the starting role that covers its scopes.
    """
    token = bearer(request)
    raw = get_api_process_settings().phlo_api_tokens
    if not token or not raw or is_regulated():
        return None
    entry = next(
        (
            entry
            for known, entry in _api_tokens(raw).items()
            if compare_digest(known.encode(), token.encode())
        ),
        None,
    )
    if entry is None:
        return None
    scopes = entry.get("scopes") or []
    scopes = scopes.replace(",", " ").split() if isinstance(scopes, str) else list(scopes)
    return _of_token(str(entry.get("subject") or "token"), scopes, "phlo-api-token")


def _of_token(subject: str, scopes: Collection[str], source: str) -> AuthResult:
    """The caller that a token stands for, with the starting role of its widest scope."""
    groups = [group for scope, group in _GROUP_OF_SCOPE.items() if scope in scopes]
    principal = AuthPrincipal(
        subject=subject,
        principal_type="service",
        issuer=API_TOKENS,
        groups=tuple(groups[:1]),
        attributes={
            "scopes": " ".join(map(str, scopes)),
            "authentication_source": source,
        },
    )
    return AuthResult(
        authenticated=True,
        principal=principal,
        session=AuthenticatedSession(
            principal=principal, auth_method="bearer_token", provider_name="phlo_api_tokens"
        ),
        reason_code="authenticated",
    )


def _api_tokens(raw: str) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=503,
            detail={
                "error": "service_unavailable",
                "reason": "PHLO_API_TOKENS is not a JSON object.",
            },
        )
    return {str(token): entry for token, entry in payload.items() if isinstance(entry, dict)}


def _authenticate_managed_service_account(request: Request) -> AuthResult | None:
    """Authenticate a Phlo-issued service secret against its stored hash."""
    if not get_process_settings().phlo_identity_authority_enabled:
        return None
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer "):
        return None
    if "." in authorization[7:]:
        # Managed secrets are URL-safe base64 with no dots; a JWT from the
        # identity provider never needs the identity store to authenticate.
        return None

    from phlo.identity.authority import IdentityAuthority
    from phlo.plugins.observatory_settings import StorageUnavailableError

    try:
        matched = IdentityAuthority().authenticate_service_token(authorization[7:])
    except StorageUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": "service_unavailable", "reason": "identity_authority_unavailable"},
        ) from exc
    if matched is None:
        return None

    subject, name = matched
    principal = AuthPrincipal(
        subject=subject,
        principal_type="service",
        issuer="phlo-identity-authority",
        attributes={"name": name, "authentication_source": "phlo-service-account"},
    )
    return AuthResult(
        authenticated=True,
        principal=principal,
        session=AuthenticatedSession(
            principal=principal,
            auth_method="bearer_token",
            provider_name="phlo_identity_authority",
        ),
        reason_code="authenticated",
    )


def require_principal(request: Request) -> AuthPrincipal:
    """Get the authenticated principal from the request or raise 401.

    Uses the cached result from request.state when available.
    """
    if hasattr(request.state, _AUTH_PRINCIPAL_CACHE_KEY):
        cached = request.state[_AUTH_PRINCIPAL_CACHE_KEY]
        if cached is not None:
            return cached
        if cached is None and not hasattr(request.state, _AUTH_RESULT_CACHE_KEY):
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "reason": "no_auth_result"},
            )

    result = authenticate_request(request)

    if not result.authenticated:
        logger.warning(
            "authentication_failed",
            reason_code=result.reason_code,
            path=request.url.path,
            method=request.method,
        )
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "reason": result.reason_code},
        )

    if result.principal is None:
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "reason": "invalid_identity_payload"},
        )

    request.state[_AUTH_PRINCIPAL_CACHE_KEY] = result.principal
    return result.principal
