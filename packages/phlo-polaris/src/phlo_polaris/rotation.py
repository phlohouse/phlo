"""Rotate Polaris's root credentials (``phlo secrets rotate POLARIS_ROOT_CREDENTIALS``).

Polaris keeps the root principal's secret in its realm, so ``apply`` replaces
it there with the management API's reset endpoint (``ENABLE_CREDENTIAL_RESET``,
on by default), signed in with the old credentials, then checks the new ones
obtain a token and the old ones no longer do.
"""

from __future__ import annotations

import requests

from phlo_polaris.resource import REQUEST_TIMEOUT_SECONDS
from phlo_polaris.settings import get_settings


def _split(credentials: str) -> tuple[str, str]:
    client_id, separator, client_secret = credentials.partition(":")
    if not client_id or not separator or not client_secret:
        raise ValueError("Polaris root credentials must be client_id:client_secret")
    return client_id, client_secret


def _token(credentials: str) -> str | None:
    response = requests.post(
        get_settings().oauth_token_uri(),
        auth=_split(credentials),
        data={"grant_type": "client_credentials", "scope": "PRINCIPAL_ROLE:ALL"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        return None
    return str(response.json()["access_token"])


def apply_root_credentials(context) -> None:
    """Reset the root principal's credentials from ``context.old`` to ``context.new``."""
    if _token(context.new) is not None:
        return  # already changed: an interrupted run being undone
    token = _token(context.old)
    if token is None:
        raise RuntimeError("Polaris does not accept the current root credentials")
    client_id, client_secret = _split(context.new)
    response = requests.post(
        f"{get_settings().polaris_api_uri()}/api/management/v1/principals/root/reset",
        headers={"Authorization": f"Bearer {token}"},
        json={"clientId": client_id, "clientSecret": client_secret},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"Polaris refused to reset the root credentials (HTTP {response.status_code})"
        )
    verify_root_credentials(context)


def verify_root_credentials(context) -> None:
    """Polaris issues tokens for the new root credentials and not the old ones."""
    if _token(context.new) is None:
        raise RuntimeError("Polaris does not accept the new root credentials")
    if _token(context.old) is not None:
        raise RuntimeError("Polaris still accepts the old root credentials")
