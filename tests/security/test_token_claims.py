"""Which claims of a signed token are believed, one at a time, and what a refusal is logged as."""

from __future__ import annotations

import time
from typing import Any

import pytest

from phlo.capabilities import authentication
from phlo.capabilities.authentication import AuthPrincipal, JWTAuthenticationProvider

NOW = 1_800_000_000.0
GOOD = {"sub": "ada", "exp": NOW + 60, "iat": NOW, "iss": "us", "aud": "phlo"}


@pytest.fixture(autouse=True)
def _now(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = type("Clock", (), {**vars(time), "time": staticmethod(lambda: NOW)})
    monkeypatch.setattr(authentication, "time", clock)


def provider(**changes: Any) -> JWTAuthenticationProvider:
    kept = {"secret": "s" * 40, "issuer": "us", "audience": "phlo", "leeway_seconds": 60}
    return JWTAuthenticationProvider(**(kept | changes))


@pytest.mark.parametrize(
    ("changes", "believed"),
    [
        ({}, True),
        ({"sub": " "}, False),
        ({"sub": 7}, False),
        # A minute of difference between two clocks is allowed, and no more.
        ({"exp": NOW - 60}, True),
        ({"exp": NOW - 61}, False),
        ({"iat": NOW + 60}, True),
        ({"iat": NOW + 61}, False),
        ({"nbf": NOW + 60}, True),
        ({"nbf": NOW + 61}, False),
        ({"exp": True}, False),
        ({"exp": "2027"}, False),
        ({"iat": -1}, False),
        ({"exp": 253402300800}, False),
        ({"iss": "them"}, False),
        ({"iss": None}, False),
        ({"aud": None}, False),
        ({"aud": "other"}, False),
        ({"aud": ["other", "phlo"]}, True),
        ({"aud": ["other"]}, False),
        ({"aud": "phlo-two"}, False),
    ],
)
def test_each_claim_is_checked(changes: dict[str, Any], believed: bool) -> None:
    assert provider()._validate_claims(GOOD | changes) is believed


def test_a_token_without_an_end_is_refused() -> None:
    claims = {name: value for name, value in GOOD.items() if name != "exp"}
    assert provider()._validate_claims(claims) is False


@pytest.mark.parametrize("missing", ["issuer", "audience"])
def test_regulated_mode_wants_a_named_issuer_and_audience(monkeypatch, missing: str) -> None:
    loose = provider(**{missing: None})
    assert loose._validate_claims(GOOD) is True
    monkeypatch.setattr("phlo.security.mode.is_regulated", lambda: True)
    assert loose._validate_claims(GOOD) is False
    assert provider()._validate_claims(GOOD) is True


@pytest.mark.parametrize(
    ("claimed", "groups"),
    [
        ("a, b,,", ("a", "b")),
        ([" a ", "", 3, None, "b"], ("a", "b")),
        ([], ()),
        (None, ()),
        ({"a": 1}, ()),
        (7, ()),
    ],
)
def test_groups_are_a_list_or_names_with_commas(claimed: Any, groups: tuple[str, ...]) -> None:
    assert authentication._claimed_groups(claimed) == groups


def test_a_refusal_is_logged_with_who_and_why(monkeypatch) -> None:
    said: list[tuple[str, dict[str, Any]]] = []
    logger = type(
        "L", (), {"warning": staticmethod(lambda name, **more: said.append((name, more)))}
    )
    monkeypatch.setattr(authentication, "logger", logger)
    person = AuthPrincipal(
        subject="ada", principal_type="user", issuer="us", email="ada@example.com"
    )

    authentication._log_auth_event("failure", person, "expired", "jwt", "bearer", path="/x")
    authentication._log_auth_event("failure", None, "missing", "jwt")

    assert said == [
        (
            "authentication_failure",
            {
                "event_type": "failure",
                "reason_code": "expired",
                "provider": "jwt",
                "subject": "ada",
                "principal_type": "user",
                "issuer": "us",
                "email": "ada@example.com",
                "auth_method": "bearer",
                "path": "/x",
            },
        ),
        (
            "authentication_failure",
            {"event_type": "failure", "reason_code": "missing", "provider": "jwt"},
        ),
    ]


@pytest.mark.parametrize(
    ("tokens", "problem"),
    [
        ("{", "must be valid JSON"),
        ("[]", "must be a JSON object"),
        ('{"secret-1": {"subject": "a"}, "secret-2": 3}', "token 2 must map to an object"),
        ('{"secret-1": {"subject": " "}}', "token 1 requires a non-empty"),
        ('{"secret-1": {"subject": 3}}', "token 1 requires a non-empty"),
        ('{"secret-1": {}}', "token 1 requires a non-empty"),
    ],
)
def test_a_wrong_service_token_is_named_by_its_place(monkeypatch, tokens, problem) -> None:
    monkeypatch.setenv("PHLO_AUTH_SERVICE_TOKENS", tokens)
    with pytest.raises(ValueError, match=problem) as refused:
        authentication._load_service_token_config()
    assert "secret-" not in str(refused.value)
