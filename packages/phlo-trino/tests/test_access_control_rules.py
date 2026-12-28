"""Behavioral rules for Trino access-control rendering, owner deny fallback, and rule removal."""

from __future__ import annotations

import json

from phlo_trino import access_control


def test_trino_signed_in_rules_denies_non_owners() -> None:
    rules = access_control.signed_in_rules([], for_people=["alice"])
    # Fallback schema rule must deny ownership (owner: False), never grant owner: True.
    assert rules["schemas"][-1] == {"owner": False}


def test_trino_access_control_writes_open_json_when_removing_previous_rules(
    monkeypatch,
) -> None:
    before = {"has_rules": True}
    after = {"has_rules": False}
    monkeypatch.setattr(
        access_control,
        "generate_service_files",
        lambda cfg: {
            access_control.ACCESS_CONTROL_PROPERTIES: "file" if cfg.get("has_rules") else None,
            access_control.ACCESS_CONTROL_JSON: None,
        },
    )
    enforcer = access_control.TrinoAccessPolicyEnforcer()
    change = enforcer.change_while_running(before, after)
    assert change.files[access_control.ACCESS_CONTROL_PROPERTIES] is None
    assert change.files[access_control.ACCESS_CONTROL_JSON] is not None
    parsed = json.loads(change.files[access_control.ACCESS_CONTROL_JSON])
    assert parsed["tables"] == [
        {"privileges": ["SELECT", "INSERT", "DELETE", "UPDATE", "OWNERSHIP", "GRANT_SELECT"]}
    ]
