"""Built-in authentication providers for the capability registry.

Provides static, reverse-proxy, service-token, and JWT providers. Each loads
its configuration from environment variables first, falling back to
phlo.yaml; register_default_capability_providers activates a provider only
when it is explicitly enabled in configuration.
Imported by application composition (phlo.application.discovery) and phlo.security.
Registers default providers into the phlo.capabilities registry at activation time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import threading
import time
from datetime import UTC, datetime
from functools import lru_cache
from time import monotonic
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import (
    AuthenticatedSession,
    AuthenticationProvider,
    AuthPrincipal,
    AuthResult,
    BrowserLoginStart,
    LogoutResult,
    RequestContext,
)
from phlo.capabilities.registry import register_capability
from phlo.capabilities.specs import AuthenticationProviderSpec
from phlo.capabilities.support import CapabilitySupport
from phlo.config.process import JwtTimingSettings, get_process_settings
from phlo.config.project import (
    get_authentication_config,
)
from phlo.config.sharing import ISSUER, NOBODY_LOOKS, PROVIDER, Sharing, shared, someone_came
from phlo.logging_context import get_logger
from phlo.security.oidc_identity import OIDCIdentityValidator

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

# Without sign-in (the default; `phlo services init --auth` adds it) every
# request is this user.
NO_AUTH_USER = "dev_user"
NO_AUTH_EMAIL = "dev@localhost"


def _authentication_subconfig(name: str) -> dict[str, Any]:
    """Return a provider-specific authentication config block from phlo.yaml."""
    auth_config = get_authentication_config()
    raw = auth_config.get(name)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"phlo.yaml authentication.{name} must be a mapping")
    return raw


def _optional_bool(value: Any, *, path: str) -> bool | None:
    """Validate an optional boolean config value."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raise ValueError(f"{path} must be a boolean")


def _string_dict(value: Any, *, path: str) -> dict[str, dict[str, Any]]:
    """Validate a token-keyed config mapping."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be a mapping")

    normalized: dict[str, dict[str, Any]] = {}
    for position, (key, item) in enumerate(value.items(), 1):
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{path} keys must be non-empty strings")
        if not isinstance(item, dict):
            # The key is the token itself, so the message must not repeat it.
            raise ValueError(f"{path} entry {position} must be a mapping")
        normalized[key] = item
    return normalized


def _string_list(value: Any, *, path: str) -> list[str] | None:
    """Validate a list of non-empty strings."""
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError(f"{path} must be a list")

    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{path} entries must be strings")
        stripped = item.strip()
        if not stripped:
            raise ValueError(f"{path} entries cannot be empty")
        normalized.append(stripped)
    return normalized


def _optional_string(value: Any, *, path: str) -> str | None:
    """Validate an optional non-empty string."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{path} must be a string")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{path} cannot be empty")
    return normalized


def _log_auth_event(
    event_type: str,
    principal: AuthPrincipal | None,
    reason_code: str,
    provider_name: str,
    auth_method: str | None = None,
    **extra: Any,
) -> None:
    """Log a refused request, or a person's sign-in.

    Every request authenticates, and one page sends dozens, so a success is logged once per
    sign-in. The rest are kept for debugging: ``api.audit`` is what records each access.
    """
    log_args = {
        "event_type": event_type,
        "reason_code": reason_code,
        "provider": provider_name,
    }
    if principal:
        log_args["subject"] = principal.subject
        log_args["principal_type"] = principal.principal_type
        if principal.issuer:
            log_args["issuer"] = principal.issuer
        if principal.email:
            log_args["email"] = principal.email
    if auth_method:
        log_args["auth_method"] = auth_method
    log_args.update(extra)

    event_name = f"authentication_{event_type}"
    if event_type != "success":
        logger.warning(event_name, **log_args)
    elif principal is not None and _sign_ins.is_new(provider_name, principal):
        logger.info(event_name, **log_args)
    else:
        logger.debug(event_name, **log_args)


class _SignIns:
    """The sign-ins this process has seen, to tell a new one from the next request."""

    # No provider tells when a person leaves. Who was away this long has signed in again.
    away_seconds = 3600.0
    most = 10_000

    def __init__(self) -> None:
        self._seen: dict[tuple[str, ...], float] = {}
        self._lock = threading.Lock()

    def is_new(self, provider: str, principal: AuthPrincipal) -> bool:
        """Whether this request is the first of a sign-in; never for the user without one."""
        if principal.attributes.get("mode") == "development":
            return False
        # What an identity provider keeps the same while it renews the token of one sign-in.
        session = principal.claims.get("sid") or principal.claims.get("auth_time") or ""
        key = (provider, principal.issuer or "", principal.subject, str(session))
        now = monotonic()
        with self._lock:
            last = self._seen.pop(key, None)
            # The one seen longest ago is first, so that the oldest leave.
            self._seen[key] = now
            if len(self._seen) > self.most:
                del self._seen[next(iter(self._seen))]
        return last is None or now - last > self.away_seconds


_sign_ins = _SignIns()


def _same(known: str, given: str) -> bool:
    """Compare a secret in constant time, whatever characters a request sends."""
    # compare_digest refuses text that is not ASCII, and a header can hold any.
    return hmac.compare_digest(
        known.encode("utf-8", "surrogatepass"), given.encode("utf-8", "surrogatepass")
    )


def bearer_token(authorization: str) -> str | None:
    """The token in an ``Authorization`` header, or None when it holds another kind of sign-in."""
    scheme, separator, token = authorization.partition(" ")
    # The name of the scheme has no case.
    return token if separator and scheme.lower() == "bearer" else None


class StaticAuthenticationProvider(AuthenticationProvider):
    """Static/local development authentication provider.

    This provider is intended for development and testing only.
    It validates against configured static users or always succeeds
    when explicitly enabled in development mode.
    """

    def __init__(
        self,
        static_users: dict[str, dict[str, Any]] | None = None,
        dev_mode: bool = False,
    ):
        self._static_users = static_users or {}
        for user_data in self._static_users.values():
            subject = user_data.get("subject")
            if not isinstance(subject, str) or not subject.strip():
                # Logs name the subject, so the token cannot stand in for it.
                raise ValueError("Each static user requires a non-empty explicit subject")
        self._dev_mode = dev_mode

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate using static credentials or dev mode."""
        token = bearer_token(request_context.headers.get("authorization", ""))

        if token is not None:
            session = self.validate_token(token)
            if session:
                _log_auth_event(
                    "success",
                    session.principal,
                    "authenticated",
                    "static",
                    auth_method="bearer_token",
                    path=request_context.path,
                )
                return AuthResult(
                    authenticated=True,
                    principal=session.principal,
                    session=session,
                    reason_code="authenticated",
                )
            _log_auth_event(
                "failure",
                None,
                "invalid_token",
                "static",
                auth_method="bearer_token",
                path=request_context.path,
            )
            # Someone who says who they are is not whoever is at this computer.
            return AuthResult(authenticated=False, reason_code="invalid_token")

        if self._dev_mode:
            dev_principal = AuthPrincipal(
                subject=NO_AUTH_USER,
                principal_type="user",
                email=NO_AUTH_EMAIL,
                groups=("admin",),
                attributes={"mode": "development"},
            )
            session = AuthenticatedSession(
                principal=dev_principal,
                auth_method="static",
                provider_name="static",
                session_id=secrets.token_urlsafe(32),
                attributes={"mode": "development"},
            )
            _log_auth_event(
                "success",
                dev_principal,
                "authenticated",
                "static",
                auth_method="static",
                path=request_context.path,
            )
            return AuthResult(
                authenticated=True,
                principal=dev_principal,
                session=session,
                reason_code="authenticated",
            )

        return AuthResult(
            authenticated=False,
            reason_code="missing_credentials",
        )

    def current_principal(self, request_context: RequestContext) -> AuthPrincipal | None:
        """Get current principal from request context."""
        result = self.authenticate(request_context)
        return result.principal

    def validate_token(self, token: str) -> AuthenticatedSession | None:
        """Validate a bearer token."""
        matched_key: str | None = None
        # Compare every configured key in full rather than dict-lookup by
        # token: comparison time must not reveal whether a prefix matched.
        for key in self._static_users:
            if _same(key, token):
                matched_key = key
        if matched_key is not None:
            user_data = self._static_users[matched_key]
            principal = AuthPrincipal(
                subject=user_data["subject"],
                principal_type=user_data.get("principal_type", "user"),
                email=user_data.get("email"),
                groups=_claimed_groups(user_data.get("groups")),
                claims=user_data.get("claims", {}),
                attributes=user_data.get("attributes", {}),
            )
            return AuthenticatedSession(
                principal=principal,
                auth_method="bearer_token",
                provider_name="static",
                session_id=secrets.token_urlsafe(32),
            )
        return None

    def start_login(self) -> BrowserLoginStart:
        """Start login flow (not supported in static provider)."""
        raise NotImplementedError("Static provider does not support browser login")

    def finish_login(self, request_context: RequestContext) -> AuthResult:
        """Finish login flow (not supported in static provider)."""
        raise NotImplementedError("Static provider does not support browser login")

    def logout(self, request_context: RequestContext) -> LogoutResult:
        """Log out the current user. Static tokens leave no session behind."""
        return LogoutResult(success=True)


class ProxyAuthenticationProvider(AuthenticationProvider):
    """Reverse-proxy asserted identity authentication provider.

    This provider validates requests from trusted reverse proxies that
    assert user identity through headers. It uses CIDR notation for
    trusted proxy configuration.
    """

    def __init__(
        self,
        trusted_proxies: list[str] | None = None,
        header_subject: str = "X-Remote-User",
        header_email: str = "X-Remote-Email",
        header_groups: str = "X-Remote-Groups",
        shared_secret: str | None = None,
    ):
        self._trusted_networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        self._trusted_hosts: set[str] = set()
        for proxy in trusted_proxies or ["127.0.0.1/32", "::1/128"]:
            try:
                if "/" in proxy:
                    network = ipaddress.ip_network(proxy, strict=False)
                    self._trusted_networks.append(network)
                else:
                    self._trusted_hosts.add(proxy)
            except ValueError:
                logger.warning("invalid_trusted_proxy_config", proxy=proxy)
        self._header_subject = header_subject.lower()
        self._header_email = header_email.lower()
        self._header_groups = header_groups.lower()
        self._signature_header = "x-phlo-proxy-signature"
        self._timestamp_header = "x-phlo-proxy-timestamp"
        self._shared_secret = shared_secret

    def _identity_headers(self, request_context: RequestContext) -> tuple[str, str | None, str]:
        """Return asserted identity fields using runtime-facing types."""
        subject = request_context.headers.get(self._header_subject, "")
        email = request_context.headers.get(self._header_email)
        groups_raw = request_context.headers.get(self._header_groups, "")
        return subject, email, groups_raw

    def _identity_payload_parts(self, request_context: RequestContext) -> tuple[str, str, str]:
        """Return the asserted identity fields bound into the proxy signature."""
        subject, email, groups_raw = self._identity_headers(request_context)
        groups = ",".join(g.strip() for g in groups_raw.split(",") if g.strip())
        return subject, email or "", groups

    def _is_from_trusted_proxy(self, request_context: RequestContext) -> bool:
        """Check if request came from a trusted proxy using CIDR matching."""
        remote_addr = request_context.remote_addr
        if remote_addr is None:
            return False
        if remote_addr in self._trusted_hosts:
            return True
        try:
            addr = ipaddress.ip_address(remote_addr)
            for network in self._trusted_networks:
                if addr in network:
                    return True
        except ValueError:
            pass
        return False

    def _verify_proxy_signature(self, request_context: RequestContext) -> bool:
        """Verify that the request was signed by a trusted proxy with the shared secret."""
        if self._shared_secret is None:
            logger.warning(
                "proxy_signature_verification_disabled",
                hint="Set shared_secret on ProxyAuthenticationProvider to enable HMAC verification",
            )
            return True
        signature = request_context.headers.get(self._signature_header)
        timestamp_str = request_context.headers.get(self._timestamp_header)
        if not signature or not timestamp_str:
            logger.debug("missing_proxy_signature", remote_addr=request_context.remote_addr)
            return False
        try:
            timestamp = int(timestamp_str)
        except ValueError:
            logger.debug("invalid_proxy_timestamp", timestamp=timestamp_str)
            return False
        now = datetime.now(UTC).timestamp()
        if abs(now - timestamp) > 300:
            logger.debug("expired_proxy_timestamp", timestamp=timestamp_str)
            return False
        subject, email, groups = self._identity_payload_parts(request_context)
        remote_addr = request_context.remote_addr or ""
        path = request_context.path or ""
        payload_parts: tuple[str, str, str, str, str, str] = (
            str(timestamp),
            remote_addr,
            path,
            subject,
            email,
            groups,
        )
        payload = ":".join(payload_parts)
        expected = hmac.new(self._shared_secret.encode(), payload.encode(), "sha256").hexdigest()
        if not _same(expected, signature):
            logger.debug("invalid_proxy_signature", remote_addr=request_context.remote_addr)
            return False
        return True

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate using proxy-asserted identity."""
        if not self._is_from_trusted_proxy(request_context):
            _log_auth_event(
                "failure",
                None,
                "invalid_identity_payload",
                "proxy",
                auth_method="proxy",
                path=request_context.path,
                remote_addr=request_context.remote_addr,
                reason="untrusted_proxy",
            )
            return AuthResult(
                authenticated=False,
                reason_code="invalid_identity_payload",
            )

        if not self._verify_proxy_signature(request_context):
            _log_auth_event(
                "failure",
                None,
                "invalid_identity_payload",
                "proxy",
                auth_method="proxy",
                path=request_context.path,
                remote_addr=request_context.remote_addr,
                reason="invalid_signature",
            )
            return AuthResult(
                authenticated=False,
                reason_code="invalid_identity_payload",
            )

        subject, email, groups_raw = self._identity_headers(request_context)
        if not subject:
            _log_auth_event(
                "failure",
                None,
                "missing_credentials",
                "proxy",
                auth_method="proxy",
                path=request_context.path,
                remote_addr=request_context.remote_addr,
            )
            return AuthResult(
                authenticated=False,
                reason_code="missing_credentials",
            )

        groups = tuple(g.strip() for g in groups_raw.split(",") if g.strip())

        principal = AuthPrincipal(
            subject=subject,
            principal_type="user",
            email=email,
            groups=groups,
            attributes={"source": "proxy"},
        )

        session = AuthenticatedSession(
            principal=principal,
            auth_method="proxy",
            provider_name="proxy",
            attributes={"remote_addr": request_context.remote_addr or "unknown"},
        )

        _log_auth_event(
            "success",
            principal,
            "authenticated",
            "proxy",
            auth_method="proxy",
            path=request_context.path,
            remote_addr=request_context.remote_addr,
        )

        return AuthResult(
            authenticated=True,
            principal=principal,
            session=session,
            reason_code="authenticated",
        )

    def current_principal(self, request_context: RequestContext) -> AuthPrincipal | None:
        """Get current principal from proxy headers."""
        result = self.authenticate(request_context)
        return result.principal

    def validate_token(self, token: str) -> AuthenticatedSession | None:
        """Validate a bearer token (not supported in proxy provider)."""
        return None

    def authenticate_proxy_identity(self, request_context: RequestContext) -> AuthResult:
        """Authenticate proxy-asserted identity (explicit flow)."""
        return self.authenticate(request_context)


class ServiceTokenAuthenticationProvider(AuthenticationProvider):
    """Service principal/token authentication provider.

    This provider validates service accounts used for automation
    and service-to-service authentication.
    """

    def __init__(
        self,
        service_tokens: dict[str, dict[str, Any]] | None = None,
    ):
        self._service_tokens = service_tokens or {}
        for token, service_data in self._service_tokens.items():
            if not isinstance(token, str) or not token.strip():
                raise ValueError("Each service token configuration requires a non-empty token")
            if not isinstance(service_data, dict):
                raise ValueError("Each service token must map to an object")
            subject = service_data.get("subject")
            if not isinstance(subject, str) or not subject.strip():
                raise ValueError(
                    "Each service token configuration requires a non-empty explicit subject"
                )

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate using service token."""
        token = bearer_token(request_context.headers.get("authorization", ""))

        if token is not None:
            session = self.validate_token(token)
            if session:
                return AuthResult(
                    authenticated=True,
                    principal=session.principal,
                    session=session,
                    reason_code="authenticated",
                )

        return AuthResult(
            authenticated=False,
            reason_code="missing_credentials",
        )

    def current_principal(self, request_context: RequestContext) -> AuthPrincipal | None:
        """Get current principal from request context."""
        result = self.authenticate(request_context)
        return result.principal

    def validate_token(self, token: str) -> AuthenticatedSession | None:
        """Validate a service token."""
        # Same constant-time scan as the static provider: never leak match
        # progress through comparison timing.
        matched_key: str | None = None
        for key in self._service_tokens:
            if _same(key, token):
                matched_key = key
        if matched_key is not None:
            service_data = self._service_tokens[matched_key]
            principal = AuthPrincipal(
                subject=service_data["subject"],
                principal_type="service",
                issuer=service_data.get("issuer"),
                email=service_data.get("email"),
                groups=_claimed_groups(service_data.get("groups")),
                claims=service_data.get("claims", {}),
                attributes=service_data.get("attributes", {}),
            )
            return AuthenticatedSession(
                principal=principal,
                auth_method="bearer_token",
                provider_name="service_token",
                session_id=secrets.token_urlsafe(32),
                attributes={"service": "true"},
            )
        return None


class JWTAuthenticationProvider(AuthenticationProvider):
    """JWT Bearer token authentication provider.

    Uses issuer-pinned RS256/JWKS validation when ``jwks_url`` is configured;
    otherwise retains the explicit HS256 shared-secret mode for existing
    non-production deployments.

    Configuration via phlo.yaml:
        authentication:
          jwt:
            secret: "your-256-bit-secret"
            issuer: "https://issuer.example.com"  # optional
            audience: "phlo"  # optional
    """

    def __init__(
        self,
        secret: str | None = None,
        issuer: str | None = None,
        audience: str | None = None,
        leeway_seconds: int = 60,
        jwks_url: str | None = None,
        groups_claim: str = "groups",
        ca_file: str | None = None,
        cache_ttl_seconds: int = 300,
        refresh_min_interval_seconds: int = 5,
        allow_insecure_loopback_http: bool = False,
    ):
        if jwks_url:
            if secret:
                raise ValueError("JWT secret and JWKS verification are mutually exclusive")
            if not issuer or not audience:
                raise ValueError("JWT JWKS verification requires issuer and audience")
            self._oidc_validator = OIDCIdentityValidator(
                issuer=issuer,
                audience=audience,
                jwks_url=jwks_url,
                groups_claim=groups_claim,
                leeway_seconds=leeway_seconds,
                cache_ttl_seconds=cache_ttl_seconds,
                refresh_min_interval_seconds=refresh_min_interval_seconds,
                ca_file=ca_file,
                allow_insecure_loopback_http=allow_insecure_loopback_http,
            )
            self._secret = b""
        else:
            if not secret:
                raise ValueError("JWT secret is required when no JWKS URL is configured")
            self._secret = secret.encode("utf-8")
            self._oidc_validator = None
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_seconds

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate using JWT bearer token."""
        token = bearer_token(request_context.headers.get("authorization", ""))

        if token is None:
            return AuthResult(
                authenticated=False,
                reason_code="missing_bearer_token",
            )

        session = self.validate_token(token)
        if session:
            _log_auth_event(
                "success",
                session.principal,
                "authenticated",
                "jwt",
                auth_method="bearer_token",
                path=request_context.path,
            )
            return AuthResult(
                authenticated=True,
                principal=session.principal,
                session=session,
                reason_code="authenticated",
            )

        _log_auth_event(
            "failure",
            None,
            "invalid_token",
            "jwt",
            auth_method="bearer_token",
            path=request_context.path,
        )
        return AuthResult(
            authenticated=False,
            reason_code="invalid_token",
        )

    def current_principal(self, request_context: RequestContext) -> AuthPrincipal | None:
        """Get current principal from request context."""
        result = self.authenticate(request_context)
        return result.principal

    def validate_token(self, token: str) -> AuthenticatedSession | None:
        """Validate a JWT token and return session if valid."""
        if self._oidc_validator is not None:
            principal = self._oidc_validator.validate(token)
            if principal is None:
                return None
            return AuthenticatedSession(
                principal=principal,
                auth_method="bearer_token",
                provider_name="jwt",
                session_id=secrets.token_urlsafe(32),
                attributes={
                    "jwt_issuer": self._issuer or "",
                    "jwt_audience": self._audience or "",
                    "jwt_issuer_validated": "true",
                    "jwt_audience_validated": "true",
                },
            )
        try:
            header, payload, signature = token.split(".")
            if not all([header, payload, signature]):
                return None

            if not self._verify_signature(header, payload, signature):
                logger.warning("jwt_signature_invalid")
                return None

            claims = self._decode_payload(payload)
            if not isinstance(claims, dict):
                logger.warning("jwt_claims_not_an_object")
                return None

            if not self._validate_claims(claims):
                return None

            email = claims.get("email")
            principal = AuthPrincipal(
                subject=claims.get("sub", ""),
                principal_type="user",
                issuer=claims.get("iss"),
                email=email if isinstance(email, str) else None,
                groups=_claimed_groups(claims.get("groups")),
                claims=claims,
                attributes={
                    "name": claims.get("name", ""),
                    "preferred_username": claims.get("preferred_username", ""),
                },
            )

            session_id = claims.get("jti") or secrets.token_urlsafe(32)

            return AuthenticatedSession(
                principal=principal,
                auth_method="bearer_token",
                provider_name="jwt",
                session_id=session_id,
                issued_at=datetime.fromtimestamp(claims.get("iat", 0), tz=UTC),
                expires_at=datetime.fromtimestamp(claims.get("exp", 0), tz=UTC),
                attributes={
                    "jwt_issuer": claims.get("iss", ""),
                    "jwt_audience": str(claims.get("aud", "")),
                    "jwt_issuer_validated": "true" if self._issuer else "false",
                    "jwt_audience_validated": "true" if self._audience else "false",
                },
            )
        except (ValueError, KeyError) as e:
            logger.warning("jwt_parse_error", error=str(e))
            return None

    def _verify_signature(self, header_b64: str, payload_b64: str, signature_b64: str) -> bool:
        """Verify JWT signature using HS256."""
        try:
            header = self._decode_payload(header_b64)
            if header.get("alg") != "HS256":
                logger.warning("jwt_algorithm_rejected", algorithm=header.get("alg"))
                return False
            message = f"{header_b64}.{payload_b64}".encode()
            expected = hmac.new(self._secret, message, hashlib.sha256).digest()
            padded_signature = signature_b64 + "=" * (-len(signature_b64) % 4)
            actual = base64url_decode(padded_signature)
            return hmac.compare_digest(expected, actual)
        except Exception:
            return False

    def _decode_payload(self, payload_b64: str) -> dict[str, Any]:
        """Decode base64url-encoded JWT payload."""
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        decoded = base64url_decode(padded)
        return json.loads(decoded.decode("utf-8"))

    def _validate_claims(self, claims: dict[str, Any]) -> bool:
        """Validate JWT claims including expiration."""
        now = time.time()

        if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
            logger.warning("jwt_subject_missing")
            return False

        from phlo.security.mode import is_regulated

        if is_regulated() and (not self._issuer or not self._audience):
            logger.warning("jwt_regulated_issuer_audience_missing")
            return False

        exp = claims.get("exp", 0)
        iat = claims.get("iat", 0)
        nbf = claims.get("nbf", 0)
        if not all(_is_time(moment) for moment in (exp, iat, nbf)):
            logger.warning("jwt_time_invalid")
            return False

        if exp < now - self._leeway:
            logger.warning("jwt_token_expired", exp=exp, now=now)
            return False

        if iat > now + self._leeway:
            logger.warning("jwt_token_future", iat=iat, now=now)
            return False

        if nbf > now + self._leeway:
            logger.warning("jwt_token_not_yet_valid", nbf=nbf, now=now)
            return False

        if self._issuer and claims.get("iss") != self._issuer:
            logger.warning("jwt_issuer_mismatch", expected=self._issuer, actual=claims.get("iss"))
            return False

        if self._audience:
            aud = claims.get("aud")
            if aud is None:
                logger.warning("jwt_audience_missing")
                return False
            aud_list = aud if isinstance(aud, list) else [aud]
            if self._audience not in aud_list:
                logger.warning("jwt_audience_mismatch", expected=self._audience, actual=aud)
                return False

        return True


def _is_time(value: object) -> bool:
    """Whether a claim is a moment that a date can hold."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and 0 <= value <= 253402300799
    )


def _claimed_groups(value: object) -> tuple[str, ...]:
    """Read the groups of a user or token: a list, or names with commas between them."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return ()
    return tuple(group.strip() for group in value if isinstance(group, str) and group.strip())


def base64url_decode(data: str | bytes) -> bytes:
    """Decode base64url-encoded string."""
    if isinstance(data, str):
        data = data.encode("ascii")
    return base64.urlsafe_b64decode(data)


@lru_cache(maxsize=8)  # Once in a process, however often its providers are registered.
def _say_no_sign_in(regulated: bool, environment: str) -> None:
    """Say loudly what it means that nobody signs in.

    No sign-in (the default, or `--no-auth`) is the operator's choice in any environment.
    """
    logger.warning(
        "auth_dev_mode_active",
        reason="All requests authenticate as dev_user with admin privileges",
        # A notice about how the project is set up, not about one run.
        standing=True,
    )
    if regulated or environment not in {"dev", "development", "local", "test"}:
        # An explicit PHLO_AUTH_DEV_MODE is the user's choice; honour it loudly.
        logger.warning(
            "auth_dev_mode_in_protected_environment",
            regulated=regulated,
            environment=environment,
            reason=(
                "PHLO_AUTH_DEV_MODE is enabled in "
                + ("regulated mode" if regulated else f"environment {environment!r}")
                + ": anyone who can reach this service is signed in as an admin"
            ),
        )


def _load_static_config() -> tuple[dict[str, dict[str, Any]], bool]:
    """Load static authentication configuration from env first, then phlo.yaml."""
    static_config = _authentication_subconfig("static")
    static_users = _string_dict(
        static_config.get("users"), path="phlo.yaml authentication.static.users"
    )

    dev_mode_env = get_process_settings().phlo_auth_dev_mode
    if dev_mode_env is not None:
        dev_mode = dev_mode_env
    else:
        dev_mode = (
            _optional_bool(
                static_config.get("dev_mode"),
                path="phlo.yaml authentication.static.dev_mode",
            )
            or False
        )

    from phlo.security.mode import is_regulated

    if dev_mode:
        _say_no_sign_in(
            is_regulated(), get_process_settings().get("PHLO_ENVIRONMENT", "dev").lower()
        )

    users_json = get_process_settings().phlo_auth_static_users
    if users_json:
        try:
            static_users = _string_dict(json.loads(users_json), path="PHLO_AUTH_STATIC_USERS")
        except json.JSONDecodeError as exc:
            # Going on with the users of phlo.yaml would let in people who were taken off.
            raise ValueError("PHLO_AUTH_STATIC_USERS must be valid JSON") from exc

    return static_users, dev_mode


def _load_proxy_config() -> dict[str, Any]:
    """Load proxy authentication configuration from env first, then phlo.yaml."""
    config = {}
    proxy_config = _authentication_subconfig("proxy")

    trusted = get_process_settings().phlo_auth_proxy_trusted_proxies
    if trusted:
        config["trusted_proxies"] = trusted
    else:
        configured = _string_list(
            proxy_config.get("trusted_proxies"),
            path="phlo.yaml authentication.proxy.trusted_proxies",
        )
        if configured:
            config["trusted_proxies"] = configured

    header_subject = get_process_settings().phlo_auth_proxy_header_subject
    if header_subject:
        config["header_subject"] = header_subject
    else:
        configured = _optional_string(
            proxy_config.get("header_subject"),
            path="phlo.yaml authentication.proxy.header_subject",
        )
        if configured:
            config["header_subject"] = configured

    header_email = get_process_settings().phlo_auth_proxy_header_email
    if header_email:
        config["header_email"] = header_email
    else:
        configured = _optional_string(
            proxy_config.get("header_email"),
            path="phlo.yaml authentication.proxy.header_email",
        )
        if configured:
            config["header_email"] = configured

    header_groups = get_process_settings().phlo_auth_proxy_header_groups
    if header_groups:
        config["header_groups"] = header_groups
    else:
        configured = _optional_string(
            proxy_config.get("header_groups"),
            path="phlo.yaml authentication.proxy.header_groups",
        )
        if configured:
            config["header_groups"] = configured

    shared_secret = get_process_settings().phlo_auth_proxy_shared_secret
    if shared_secret:
        config["shared_secret"] = shared_secret
    else:
        configured = _optional_string(
            proxy_config.get("shared_secret"),
            path="phlo.yaml authentication.proxy.shared_secret",
        )
        if configured:
            config["shared_secret"] = configured

    return config


def _load_service_token_config() -> dict[str, dict[str, Any]]:
    """Load service-token configuration from env first, then phlo.yaml."""
    service_config = _authentication_subconfig("service_token")
    service_tokens = _string_dict(
        service_config.get("tokens"),
        path="phlo.yaml authentication.service_token.tokens",
    )

    tokens_json = get_process_settings().phlo_auth_service_tokens
    if tokens_json:
        try:
            service_tokens = json.loads(tokens_json)
        except json.JSONDecodeError as exc:
            raise ValueError("PHLO_AUTH_SERVICE_TOKENS must be valid JSON") from exc

    if not isinstance(service_tokens, dict):
        raise ValueError("PHLO_AUTH_SERVICE_TOKENS must be a JSON object")

    # The messages count the tokens, because a token is a secret.
    for position, service_data in enumerate(service_tokens.values(), 1):
        if not isinstance(service_data, dict):
            raise ValueError(f"Service token {position} must map to an object")
        subject = service_data.get("subject")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError(f"Service token {position} requires a non-empty explicit subject")

    return service_tokens


def _load_jwt_config() -> dict[str, Any]:
    """Load JWT authentication configuration from env first, then phlo.yaml."""
    jwt_config = _authentication_subconfig("jwt")
    overrides = get_process_settings()
    timing = JwtTimingSettings()

    def value(name: str, config_key: str, default: Any = None) -> Any:
        owner = timing if name.lower() in JwtTimingSettings.model_fields else overrides
        override = getattr(owner, name.lower())
        # The stack passes every variable on, empty when nobody set it.
        if override not in (None, ""):
            return override
        return jwt_config.get(config_key, default)

    def integer(name: str, config_key: str, default: int) -> int:
        raw = value(name, config_key, default)
        try:
            return int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be an integer") from exc

    def optional_string(name: str, config_key: str) -> str | None:
        raw = value(name, config_key)
        return None if raw is None or raw == "" else _optional_string(raw, path=name)

    allow_insecure_http = str(
        value("PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP", "allow_insecure_loopback_http", "")
    ).strip().lower() in {"1", "true", "yes", "on"}
    if allow_insecure_http and _protected_deployment():
        # The operator's choice; say what it means.
        logger.warning(
            "jwt_insecure_http_issuer",
            reason="PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP is set in production or regulated mode; "
            "tokens and keys travel without TLS",
        )
    jwks_url = optional_string("PHLO_AUTH_JWT_JWKS_URL", "jwks_url")
    secret = value("PHLO_AUTH_JWT_SECRET", "secret", "") or None
    if secret and jwks_url:
        # Earlier releases generated a legacy shared secret into every
        # project's secrets file. Issuer keys verify tokens; the secret never does.
        logger.warning("jwt_legacy_secret_ignored", reason="jwks_configured")
        secret = None
    return {
        "secret": secret,
        "issuer": optional_string("PHLO_AUTH_JWT_ISSUER", "issuer"),
        "audience": optional_string("PHLO_AUTH_JWT_AUDIENCE", "audience"),
        "jwks_url": jwks_url,
        "groups_claim": optional_string("PHLO_AUTH_JWT_GROUPS_CLAIM", "groups_claim") or "groups",
        "ca_file": optional_string("PHLO_AUTH_JWT_CA_FILE", "ca_file"),
        "leeway_seconds": integer("PHLO_AUTH_JWT_LEEWAY", "leeway_seconds", 60),
        "cache_ttl_seconds": integer(
            "PHLO_AUTH_JWT_JWKS_CACHE_TTL_SECONDS", "jwks_cache_ttl_seconds", 300
        ),
        "refresh_min_interval_seconds": integer(
            "PHLO_AUTH_JWT_REFRESH_MIN_INTERVAL_SECONDS", "refresh_min_interval_seconds", 5
        ),
        "allow_insecure_loopback_http": allow_insecure_http,
    }


def _protected_deployment() -> bool:
    """Return whether this process serves a production or regulated deployment."""
    from phlo.security.mode import is_regulated

    environment = str(get_process_settings().phlo_environment or "development").lower()
    return is_regulated() or environment in {"prod", "production"}


def _provider_enabled(
    provider_name: str,
    *,
    env_enabled: bool | None,
    config_block: dict[str, Any],
    selected_provider: str | None,
    configured_payload: Any,
) -> bool:
    """Return whether a built-in provider is explicitly enabled."""
    if env_enabled is not None:
        return env_enabled

    enabled = _optional_bool(
        config_block.get("enabled"),
        path=f"phlo.yaml authentication.{provider_name}.enabled",
    )
    if enabled is not None:
        return enabled

    if selected_provider == provider_name:
        return True

    return bool(configured_payload)


class SharedAuthenticationProvider(JWTAuthenticationProvider):
    """People who came in by the address of ``phlo share``, and commands of the owner."""

    def __init__(self, sharing: Sharing, root: Path) -> None:
        super().__init__(secret=sharing.token_key, issuer=ISSUER, audience=sharing.address)
        self._root = root

    def authenticate(self, request_context: RequestContext) -> AuthResult:
        """Authenticate by the token, and remember that a person was there, if one was."""
        result = super().authenticate(request_context)
        if (
            result.principal is not None
            and result.principal.subject != NO_AUTH_USER
            and NOBODY_LOOKS not in request_context.headers
        ):
            someone_came(self._root)
        return result


def _register_shared_provider() -> None:
    """Register what checks the sign-in of ``phlo share``, while a project is shared."""
    from phlo.config.project import _default_project_root

    root = _default_project_root()
    sharing = shared(root)
    if sharing is None:
        return
    register_capability(
        "authentication_provider",
        AuthenticationProviderSpec(
            name=PROVIDER,
            provider=SharedAuthenticationProvider(sharing, root),
            metadata={
                "auth_method": "bearer_token",
                "supports_browser_login": False,
                "supports_proxy_auth": False,
                "supports_service_tokens": False,
            },
            support=CapabilitySupport(supports_permissions=False, supports_attributes=True),
        ),
    )


def register_default_capability_providers() -> None:
    """Register authentication providers only when explicitly enabled via config.

    Authentication providers are security-sensitive and must be explicitly
    enabled via environment variables, not auto-registered on startup.
    """
    from phlo.config.project import get_configured_authentication_provider_name

    selected_provider = get_configured_authentication_provider_name()
    _register_shared_provider()

    static_block = _authentication_subconfig("static")
    static_users, dev_mode = _load_static_config()
    if _provider_enabled(
        "static",
        env_enabled=get_process_settings().phlo_auth_static_enabled,
        config_block=static_block,
        selected_provider=selected_provider,
        configured_payload=static_users or dev_mode,
    ):
        register_capability(
            "authentication_provider",
            AuthenticationProviderSpec(
                name="static",
                provider=StaticAuthenticationProvider(
                    static_users=static_users,
                    dev_mode=dev_mode,
                ),
                metadata={
                    "auth_method": "static",
                    "supports_browser_login": False,
                    "supports_proxy_auth": False,
                    "supports_service_tokens": True,
                    "dev_mode": dev_mode,
                },
                support=CapabilitySupport(
                    supports_permissions=False,
                    supports_attributes=True,
                ),
            ),
        )

    proxy_block = _authentication_subconfig("proxy")
    proxy_config = _load_proxy_config()
    if _provider_enabled(
        "proxy",
        env_enabled=get_process_settings().phlo_auth_proxy_enabled,
        config_block=proxy_block,
        selected_provider=selected_provider,
        configured_payload=proxy_config,
    ):
        register_capability(
            "authentication_provider",
            AuthenticationProviderSpec(
                name="proxy",
                provider=ProxyAuthenticationProvider(**proxy_config),
                metadata={
                    "auth_method": "proxy",
                    "supports_browser_login": False,
                    "supports_proxy_auth": True,
                    "supports_service_tokens": False,
                },
                support=CapabilitySupport(
                    supports_permissions=False,
                    supports_attributes=True,
                ),
            ),
        )

    service_token_block = _authentication_subconfig("service_token")
    service_tokens = _load_service_token_config()
    if _provider_enabled(
        "service_token",
        env_enabled=get_process_settings().phlo_auth_service_enabled,
        config_block=service_token_block,
        selected_provider=selected_provider,
        configured_payload=service_tokens,
    ):
        register_capability(
            "authentication_provider",
            AuthenticationProviderSpec(
                name="service_token",
                provider=ServiceTokenAuthenticationProvider(
                    service_tokens=service_tokens,
                ),
                metadata={
                    "auth_method": "bearer_token",
                    "supports_browser_login": False,
                    "supports_proxy_auth": False,
                    "supports_service_tokens": True,
                },
                support=CapabilitySupport(
                    supports_permissions=False,
                    supports_attributes=True,
                ),
            ),
        )

    jwt_block = _authentication_subconfig("jwt")
    jwt_config = _load_jwt_config()
    if _provider_enabled(
        "jwt",
        env_enabled=get_process_settings().phlo_auth_jwt_enabled,
        config_block=jwt_block,
        selected_provider=selected_provider,
        configured_payload=jwt_config.get("secret") or jwt_config.get("jwks_url"),
    ):
        if not jwt_config.get("secret") and not jwt_config.get("jwks_url"):
            logger.error("jwt_provider_requires_secret_or_jwks")
        else:
            register_capability(
                "authentication_provider",
                AuthenticationProviderSpec(
                    name="jwt",
                    provider=JWTAuthenticationProvider(**jwt_config),
                    metadata={
                        "auth_method": "bearer_token",
                        "supports_browser_login": False,
                        "supports_proxy_auth": False,
                        "supports_service_tokens": False,
                        "algorithm": "RS256" if jwt_config.get("jwks_url") else "HS256",
                    },
                    support=CapabilitySupport(
                        supports_permissions=False,
                        supports_attributes=True,
                    ),
                ),
            )
