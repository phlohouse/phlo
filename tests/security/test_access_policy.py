"""Engine-agnostic access policies: validation and the enforcer capability lookup."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo.application.access_policies import check_access_policies
from phlo.security import access_policy
from phlo.security.access_policy import parse_access_policies

POLICY = {
    "table": "sales.customers",
    "users": ["analyst"],
    "column_masks": {"email": "'***'"},
    "row_filter": "region = 'EU'",
}


def _no_enforcers(monkeypatch: pytest.MonkeyPatch, enforcers: list | None = None) -> None:
    registry = SimpleNamespace(list=lambda family: enforcers or [])
    monkeypatch.setattr("phlo.application.access_policies.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.application.access_policies.get_capability_registry", lambda: registry
    )


def test_absent_key_is_the_default_and_needs_no_enforcer(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_enforcers(monkeypatch)
    assert check_access_policies({}) is None
    assert check_access_policies({"trino": {}}) is None


def test_configured_without_an_enforcer_fails_from_the_capability_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _no_enforcers(monkeypatch)
    with pytest.raises(ValueError) as error:
        check_access_policies({"access_policies": [POLICY]})
    message = str(error.value)
    assert message.startswith("access_policies is configured")
    assert access_policy.CAPABILITY in message


def test_every_declared_enforcer_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    class Enforcer:
        def validate(self, policies) -> None:
            seen.append(policies.tables[0].table)
            raise ValueError("access_policies.0.row_filter: engine says no")

    _no_enforcers(monkeypatch, [SimpleNamespace(name="engine", provider=Enforcer())])
    with pytest.raises(ValueError, match="engine says no"):
        check_access_policies({"access_policies": [POLICY]})
    assert seen == ["sales.customers"]


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"access_policies": "x"}, "access_policies: must be a list"),
        ({"access_policies": []}, "access_policies: must be a list"),
        ({"access_policies": [{**POLICY, "table": "customers"}]}, "access_policies.0.table"),
        ({"access_policies": [{**POLICY, "except_users": ["a"]}]}, "exactly one of users"),
        ({"access_policies": [{"table": "s.t", "users": ["a"]}]}, "column_masks and/or"),
        ({"access_policies": [{**POLICY, "users": ["a b"]}]}, "access_policies.0.users"),
        ({"access_policies": [{**POLICY, "row_filter": " "}]}, "access_policies.0.row_filter"),
        ({"access_policies": [{**POLICY, "extra": 1}]}, "access_policies.0.extra"),
        (
            {"access_policies": [POLICY, {**POLICY, "users": ["analyst", "b"]}]},
            "access_policies.1: user 'analyst' is already restricted",
        ),
    ],
)
def test_invalid_policies_name_the_key(config: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_access_policies(config)
