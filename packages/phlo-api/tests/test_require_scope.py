"""Scope enforcement on phlo-api mutations across authorization modes.

`require_scope` must hand out the development principal only in pure local
development: authorization mode ``optional`` and no production/regulated HTTP
authorization requirement (ADR 0047 decision 2). Every other combination
resolves the request principal and enforces the scope (issue #981).
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from phlo_api.api.operation_controls import require_scope


def _apply_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    *,
    environment: str | None = None,
    regulated: str | None = None,
    authorization_mode: str | None = None,
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for var, value in (
        ("PHLO_ENVIRONMENT", environment),
        ("PHLO_REGULATED", regulated),
        ("PHLO_AUTHORIZATION_MODE", authorization_mode),
    ):
        if value is None:
            monkeypatch.delenv(var, raising=False)
        else:
            monkeypatch.setenv(var, value)


def _anonymous_request(headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/observatory/branches/actions",
            "headers": headers or [],
        }
    )


@pytest.mark.parametrize(
    ("environment", "regulated", "authorization_mode"),
    [
        ("production", "false", None),
        ("prod", None, None),
        (None, None, "required"),
        (None, "true", None),
    ],
)
def test_require_scope_rejects_anonymous_when_required(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    environment: str | None,
    regulated: str | None,
    authorization_mode: str | None,
) -> None:
    """require_scope itself raises 401 (no middleware in the call path)."""
    _apply_env(
        monkeypatch,
        tmp_path,
        environment=environment,
        regulated=regulated,
        authorization_mode=authorization_mode,
    )

    with pytest.raises(HTTPException) as excinfo:
        require_scope(_anonymous_request(), "lakehouse:operate")
    assert excinfo.value.status_code == 401


@pytest.mark.parametrize("environment", [None, "development"])
@pytest.mark.parametrize("regulated", [None, "false"])
@pytest.mark.parametrize("authorization_mode", [None, "optional"])
def test_require_scope_returns_dev_principal_in_local_development(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    environment: str | None,
    regulated: str | None,
    authorization_mode: str | None,
) -> None:
    """Pure local development still resolves the development principal."""
    _apply_env(
        monkeypatch,
        tmp_path,
        environment=environment,
        regulated=regulated,
        authorization_mode=authorization_mode,
    )

    principal = require_scope(_anonymous_request(), "admin")
    assert principal == {"subject": "development:anonymous", "scopes": ["admin"]}


def test_require_scope_insufficient_token_scope_is_403(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A bearer token without the required scope gets 403, not 401."""
    _apply_env(monkeypatch, tmp_path, authorization_mode="required")
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"read-token":{"subject":"reader","scopes":["lakehouse:read"]}}',
    )
    request = _anonymous_request([(b"authorization", b"Bearer read-token")])

    with pytest.raises(HTTPException) as excinfo:
        require_scope(request, "lakehouse:operate")
    assert excinfo.value.status_code == 403


def test_require_scope_accepts_token_with_scope(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """A bearer token carrying the required scope resolves its principal."""
    _apply_env(monkeypatch, tmp_path, authorization_mode="required")
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"ops-token":{"subject":"operator","scopes":["lakehouse:operate"]}}',
    )
    request = _anonymous_request([(b"authorization", b"Bearer ops-token")])

    principal = require_scope(request, "lakehouse:operate")
    assert principal["subject"] == "operator"


@pytest.mark.parametrize(
    ("roles", "ruled", "claims", "asked", "allowed"),
    [
        (("admin",), False, {}, "lakehouse:read", True),
        (("viewer",), True, {}, "lakehouse:read", True),
        # The rules say which of the things an operator may run.
        (("operator",), True, {"scope": "openid email"}, "lakehouse:operate", True),
        # Without rules nothing else would hold a viewer back.
        (("viewer",), False, {}, "lakehouse:read", False),
        (("developer",), True, {}, "admin", False),
        ((), True, {}, "lakehouse:read", False),
        # A token that says how far it goes goes no further.
        (("admin",), True, {"scope": "lakehouse:read"}, "lakehouse:operate", False),
        (("admin",), True, {"scope": "lakehouse:read"}, "lakehouse:read", True),
    ],
)
@pytest.mark.parametrize("groups", [False, True], ids=["roles", "groups"])
def test_what_the_roles_of_the_project_count_for(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    roles: tuple[str, ...],
    ruled: bool,
    claims: dict[str, str],
    asked: str,
    allowed: bool,
    groups: bool,
) -> None:
    """A role needs no groups from the sign-in service, and the project's rules decide the rest."""
    from phlo.capabilities.interfaces import AuthPrincipal, Principal

    import phlo_api.api.authorization as authorization
    import phlo_api.api.operation_controls as controls

    _apply_env(monkeypatch, tmp_path, environment="development", authorization_mode="required")
    signed_in = AuthPrincipal(
        subject="somebody", principal_type="user", groups=groups and roles, claims=claims
    )
    monkeypatch.setattr(controls, "get_request_principal", lambda _request: signed_in)
    monkeypatch.setattr(
        authorization, "get_authorization_backend", lambda: object() if ruled else None
    )
    monkeypatch.setattr(
        authorization,
        "resolve_request_principal",
        lambda _request, require_auth=False: Principal(
            subject="somebody", principal_type="user", roles=roles
        ),
    )
    if allowed:
        assert require_scope(_anonymous_request(), asked)["subject"] == "somebody"
    else:
        with pytest.raises(HTTPException) as raised:
            require_scope(_anonymous_request(), asked)
        assert raised.value.status_code == 403
