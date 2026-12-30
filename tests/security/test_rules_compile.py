"""Tests for the access rules part of the regulated mode check at startup."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig
from phlo.security import validation
from phlo.security.validation import RegulatedValidationReport, _check_rules_compile

if TYPE_CHECKING:
    import pytest


def _warnings(monkeypatch: pytest.MonkeyPatch, resource: str | None) -> list[str]:
    """What the check says about one rule for ``resource``, or about rules that do not load."""

    def load() -> CanonicalRBAC:
        if resource is None:
            raise RuntimeError("no config")
        rule: dict[str, Any] = {
            "policy_id": "read",
            "effect": "allow",
            "principal": {"roles": ["analyst"]},
            "action": "table.read",
            "resource": {"type": "table", "id_pattern": resource},
        }
        return CanonicalRBAC.from_configs(
            RolesConfig.from_dict({"version": 1, "roles": {"analyst": {"inherits": []}}}),
            PoliciesConfig.from_dict({"version": 1, "policies": [rule]}),
        )

    monkeypatch.setattr(validation, "_project_rbac_loader", lambda: SimpleNamespace(load=load))
    stores = [
        SimpleNamespace(provider=SimpleNamespace(table_root=lambda root=root: root))
        for root in ("s3://lake/warehouse", "s3://lake/warehouse/delta")
    ]
    monkeypatch.setattr("phlo.capabilities.registry.CapabilityRegistry.list", lambda *_: stores)
    report = RegulatedValidationReport(regulated_enabled=True, passed=True)
    _check_rules_compile(report)
    assert report.passed
    return report.warnings


def test_good_rules_raise_no_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every rule was reported as missing, because no service was ever asked."""
    assert _warnings(monkeypatch, "sales.*") == []


def test_a_rule_that_a_service_refuses_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    [warning] = _warnings(monkeypatch, "delta.*")
    assert warning.startswith("rules_compile(minio): A rule for delta.* would also open")


def test_rules_that_do_not_load_are_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _warnings(monkeypatch, None) == ["rules_compile: could not load RBAC config"]
