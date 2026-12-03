"""The bundled local sign-in: Dex, oauth2-proxy and the sign-in gateway.

`phlo services init` sets it up for a development stack. People sign in on
the local Dex with the generated password; the gateway publishes Observatory,
the API and the other web UIs only after sign-in, and the API verifies the
same signed tokens it would get from a real identity provider.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

# The local identity provider as the gateway, oauth2-proxy and the API see it.
LOCAL_IDP_INTERNAL_URL = "http://dex:5556/dex"
LOCAL_SIGN_IN_CLIENT_ID = "phlo"
LOCAL_SIGN_IN_SERVICES = ("oauth2-proxy", "dex", "gateway")
LOCAL_SIGN_IN_EMAIL = "admin@phlo.localhost"
# The Dex user ID of the generated account and the connector it signs in with.
LOCAL_USER_ID = "local-admin"
_LOCAL_CONNECTOR = "local"
# `phlo services init --no-auth`: no sign-in, every loopback request is this user.
NO_AUTH_USER = "dev_user"
NO_AUTH_AUTHENTICATION = {"provider": "static", "static": {"enabled": True, "dev_mode": True}}


def _protobuf_string(field: int, value: str) -> bytes:
    data = value.encode("utf-8")
    if len(data) > 127:
        raise ValueError("value too long for a one-byte protobuf length")
    return bytes([field << 3 | 2, len(data)]) + data


def local_subject(user_id: str = LOCAL_USER_ID) -> str:
    """Return the ``sub`` claim Dex gives the generated account.

    Dex encodes the user ID and connector ID as a protobuf message in
    unpadded base64url, so the subject is fixed for the generated account.
    """
    message = _protobuf_string(1, user_id) + _protobuf_string(2, _LOCAL_CONNECTOR)
    return base64.urlsafe_b64encode(message).decode("ascii").rstrip("=")


def is_local_sign_in(project: Mapping[str, Any]) -> bool:
    """Return whether phlo.yaml signs people in with the bundled identity provider."""
    authentication = project.get("authentication") or {}
    services = project.get("services") or {}
    dex = services.get("dex") if isinstance(services, Mapping) else None
    return (
        isinstance(authentication, Mapping)
        and authentication.get("provider") == "jwt"
        and isinstance(dex, Mapping)
        and dex.get("enabled") is True
    )


def is_no_auth(project: Mapping[str, Any]) -> bool:
    """Return whether phlo.yaml runs the local stack without sign-in (``--no-auth``)."""
    services = project.get("services") or {}
    dex = services.get("dex") if isinstance(services, Mapping) else None
    return (
        project.get("authentication") == NO_AUTH_AUTHENTICATION
        and isinstance(dex, Mapping)
        and dex.get("enabled") is False
    )


def local_sign_in_issuer(env_values: Mapping[str, Any]) -> str:
    """Return the issuer URL of the bundled identity provider for ``env_values``."""
    configured = str(env_values.get("PHLO_SIGN_IN_ISSUER") or "").strip()
    if configured:
        return configured.rstrip("/")
    port = str(env_values.get("DEX_PORT") or "5556").strip()
    return f"http://localhost:{port}/dex"


def sign_in_details(env_values: Mapping[str, str]) -> dict[str, str]:
    """Return the local account, its issuer and the client the gateway uses."""
    return {
        "issuer": local_sign_in_issuer(env_values),
        "email": str(env_values.get("PHLO_SIGN_IN_EMAIL") or LOCAL_SIGN_IN_EMAIL),
        "password": str(env_values.get("PHLO_SIGN_IN_PASSWORD") or ""),
        "client_id": str(env_values.get("OAUTH2_PROXY_CLIENT_ID") or LOCAL_SIGN_IN_CLIENT_ID),
        "client_secret": str(env_values.get("OAUTH2_PROXY_CLIENT_SECRET") or ""),
    }


def local_access_token(env_values: Mapping[str, str], *, timeout: float = 10) -> str:
    """Sign in as the generated account and return its access token.

    Used on this machine only, to check the stack and to reach the gateway
    from the CLI. The token is never written anywhere.
    """
    details = sign_in_details(env_values)
    if not details["password"] or not details["client_secret"]:
        raise RuntimeError("Local sign-in credentials are missing from .phlo/secrets/.env")
    response = httpx.post(
        f"{details['issuer']}/token",
        data={
            "grant_type": "password",
            "username": details["email"],
            "password": details["password"],
            "scope": "openid email profile",
        },
        auth=(details["client_id"], details["client_secret"]),
        timeout=timeout,
        trust_env=False,
    )
    response.raise_for_status()
    token = response.json().get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("The local identity provider returned no access token")
    return token


def project_env_values(project_root: Path) -> dict[str, str]:
    """Return the project's effective environment, as the CLI sees it."""
    from phlo.config.env import load_project_env

    return dict(load_project_env(project_root))


def gateway_auth_headers(url: str, project_root: Path | None = None) -> dict[str, str]:
    """Return headers that get a CLI request to ``url`` through the gateway.

    Empty unless ``url`` is on this machine and the project uses the bundled
    local sign-in, so requests elsewhere are unchanged. A failed sign-in also
    returns no headers: the gateway then refuses the request, as it should.
    """
    import ipaddress
    from urllib.parse import urlparse

    import yaml

    from phlo.config.env import load_project_env, resolve_project_root

    host = urlparse(url).hostname or ""
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        return {}
    try:
        root = resolve_project_root(project_root)
        compose = yaml.safe_load((root / ".phlo" / "docker-compose.yml").read_text("utf-8"))
        services = compose.get("services") or {}
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        return {}
    if not all(name in services for name in LOCAL_SIGN_IN_SERVICES):
        return {}
    key = str(root.resolve())
    cached = _TOKENS.get(key)
    if cached is None or cached[1] < time.monotonic():
        try:
            token = local_access_token(load_project_env(root), timeout=5)
        except (httpx.HTTPError, RuntimeError, ValueError):
            return {}
        # Tokens live an hour; sign in again well before that.
        cached = _TOKENS[key] = (token, time.monotonic() + 600)
    return {"Authorization": f"Bearer {cached[0]}"}


_TOKENS: dict[str, tuple[str, float]] = {}
