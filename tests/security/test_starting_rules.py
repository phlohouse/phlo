"""Test what the roles other than admin may do from the start."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from phlo.cli.commands.services.init import _local_access_files
from phlo.cli.commands.services.utils import dev_access_policies
from phlo.plugins.discovery.services import ServiceDefinition
from phlo.rbac.compiler import CompilerContext
from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig
from phlo.rbac.registry import COMPILER_REGISTRY
from phlo.rbac.starting_rules import STARTING_ROLES, starting_rules

API = ServiceDefinition(name="phlo-api", description="", category="api")


def _of(rules: list[dict], role: str) -> set[tuple[str, str]]:
    return {
        (rule["action"], rule["resource"]["id_pattern"])
        for rule in rules
        if rule["principal"]["roles"] == [role]
    }


def test_each_role_starts_with_the_work_its_name_says() -> None:
    rules = starting_rules(["sandbox"])
    assert ("*.read", "env=sandbox|*") in _of(rules, "viewer")
    assert ("table.query", "env=sandbox") not in _of(rules, "viewer")
    assert ("table.query", "env=sandbox") in _of(rules, "analyst")
    assert ("table.write", "env=sandbox") not in _of(rules, "analyst")
    assert ("catalog.manage", "env=sandbox") in _of(rules, "developer")
    assert ("run.manage", "env=sandbox|*") in _of(rules, "operator")
    assert not _of(rules, "service")
    assert len({rule["policy_id"] for rule in rules}) == len(rules)


def test_what_somebody_removed_does_not_come_back() -> None:
    rules = starting_rules(["sandbox"])
    assert starting_rules(["sandbox"], rules) == []
    fewer = [rule for rule in rules if rule["principal"]["roles"] != ["analyst"]]
    fewer = [rule for rule in fewer if rule["action"] != "catalog.manage"]
    assert starting_rules(["sandbox"], fewer) == []


def test_an_environment_that_somebody_closed_to_the_roles_stays_closed(tmp_path: Path) -> None:
    for path, content in _local_access_files(tmp_path, "somebody", ["sandbox", "live"]).items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(content, encoding="utf-8")
    written = tmp_path / "access" / "policies.yaml"
    first = yaml.safe_load(dev_access_policies(tmp_path, [API], ["sandbox", "live"]) or "")
    first["policies"] = [
        policy
        for policy in first["policies"]
        if not (policy["policy_id"].startswith("starting-") and "-in-live-" in policy["policy_id"])
    ]
    written.write_text(yaml.safe_dump(first), encoding="utf-8")
    assert dev_access_policies(tmp_path, [API], ["sandbox", "live"]) is None
    third = yaml.safe_load(dev_access_policies(tmp_path, [API], ["sandbox", "live", "new"]) or "")
    added = [policy["policy_id"] for policy in third["policies"][len(first["policies"]) :]]
    assert any(name.startswith("starting-viewer-in-new-") for name in added)
    assert not any("-in-live-" in name for name in added)


def test_a_new_environment_opens_to_the_roles_that_still_have_rules() -> None:
    rules = starting_rules(["sandbox"])
    fewer = [rule for rule in rules if rule["principal"]["roles"] != ["analyst"]]
    added = starting_rules(["sandbox", "live"], fewer)
    assert {rule["principal"]["roles"][0] for rule in added} == {"viewer", "developer", "operator"}
    assert {rule["resource"]["id_pattern"] for rule in added} == {"env=live", "env=live|*"}


def test_a_role_that_somebody_took_in_hand_is_theirs() -> None:
    mine = [{"policy_id": "ours", "principal": {"roles": ["viewer"]}, "action": "run.read"}]
    added = starting_rules(["sandbox"], mine, defined_roles=["admin", "analyst"])
    assert {rule["principal"]["roles"][0] for rule in added} == {"developer", "operator"}


@pytest.mark.parametrize("backend", sorted(COMPILER_REGISTRY))
def test_a_new_lakehouse_can_be_synced(tmp_path: Path, backend: str) -> None:
    """All that phlo writes is about the API: `phlo authz sync` accepts it and grants nothing."""
    files = _local_access_files(tmp_path, "somebody", ["sandbox"])
    for path, content in files.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(content, encoding="utf-8")
    kernels = ServiceDefinition(name="phlo-notebook-kernels", description="", category="api")
    policies = yaml.safe_load(dev_access_policies(tmp_path, [API, kernels], ["sandbox"]) or "")
    rbac = CanonicalRBAC(
        roles=RolesConfig.from_dict({"roles": {"admin": {}}}),
        policies=PoliciesConfig.from_dict(policies),
    )
    context = CompilerContext(backend_name=backend)
    assert COMPILER_REGISTRY[backend](None).compile(rbac, context) == []


@pytest.mark.parametrize(
    ("first", "written"), [("observatory-dev-discovery", True), ("team-readers", False)]
)
def test_only_the_file_that_phlo_wrote_gets_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    first: str,
    written: bool,
) -> None:
    monkeypatch.setenv("PHLO_VERBOSE", "1")
    folder = tmp_path / "access"
    folder.mkdir()
    (folder / "roles.yaml").write_text("roles:\n  admin: {}\n", encoding="utf-8")
    (folder / "policies.yaml").write_text(
        yaml.safe_dump({"policies": [{"policy_id": first}]}), encoding="utf-8"
    )
    content = dev_access_policies(tmp_path, [API], ["sandbox"])
    roles = {
        role
        for policy in yaml.safe_load(content or "policies: []")["policies"]
        for role in policy.get("principal", {}).get("roles", [])
    }
    assert set(STARTING_ROLES).issubset(roles) is written
    assert ("Nobody has one of these roles" in capsys.readouterr().out) is written
