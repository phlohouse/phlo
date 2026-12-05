"""Managed service-account lookup is only for Phlo-issued secrets."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from phlo.plugins.observatory_settings import StorageUnavailableError
from phlo_api.api import authentication


class _UnavailableAuthority:
    def authenticate_service_token(self, _token: str):
        raise StorageUnavailableError("identity store is down")


def _request(token: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
        }
    )


@pytest.fixture
def unavailable_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        authentication,
        "get_process_settings",
        lambda: SimpleNamespace(phlo_identity_authority_enabled=True),
    )
    monkeypatch.setattr("phlo.identity.authority.IdentityAuthority", _UnavailableAuthority)


@pytest.mark.usefixtures("unavailable_store")
def test_identity_provider_tokens_skip_the_identity_store() -> None:
    """A JWT never matches a managed secret, so an identity store outage does not block it."""
    assert authentication._authenticate_managed_service_account(_request("a.b.c")) is None


@pytest.mark.usefixtures("unavailable_store")
def test_managed_secrets_fail_closed_when_the_identity_store_is_down() -> None:
    """A secret that could be managed reports the outage instead of passing."""
    with pytest.raises(HTTPException) as raised:
        authentication._authenticate_managed_service_account(_request("secret_token-value"))
    assert raised.value.status_code == 503
