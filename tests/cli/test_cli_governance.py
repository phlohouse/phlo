"""Governance CLI tests with isolated declarations and Dataset-store capabilities.

Each test starts from an empty global flow-declaration registry and
without a durable Dataset-store provider, then restores prior capabilities.
Covers unsafe publishes failing with structured warnings, contract-governed
publishes passing, read-model export, and clean errors for bad declaration modules.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from click.testing import CliRunner

import phlo
from phlo.cli.commands.governance import governance_group
from phlo.cli.main import cli

pytestmark = pytest.mark.core_regression


def _assert_ok_payload(payload: dict) -> None:
    assert payload["ok"] is True
    assert payload["warning_count"] == 0
    assert payload["warnings"] == []
    # The canonical Dataset section is always present; without a durable
    # state store it reports unavailability instead of failing the check.
    assert payload["datasets"]["available"] is False
    assert "No durable dataset state store is registered" in payload["datasets"]["reason"]


@pytest.fixture(autouse=True)
def _isolate_governance_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from phlo.capabilities.registry import get_capability_registry

    # Workspace collection can import the API app and register provider-owned
    # stores. These tests explicitly exercise the missing durable provider case.
    registry = get_capability_registry()
    previous_stores = registry.list("dataset_state_store")
    registry.clear("dataset_state_store")
    monkeypatch.setenv("PHLO_DATASET_STATE_STORE", "durable")
    phlo.clear_flow_declarations()
    try:
        yield
    finally:
        phlo.clear_flow_declarations()
        registry.clear("dataset_state_store")
        for store in previous_stores:
            registry.register("dataset_state_store", store)


def test_governance_check_fails_for_unsafe_publish() -> None:
    @phlo.publish(table="gold.customer_health", audience=["sales"])
    def publish_customer_health() -> None:
        return None

    result = CliRunner().invoke(governance_group, ["check", "--json"])

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["warning_count"] == 2
    assert [warning["code"] for warning in payload["warnings"]] == [
        "missing_owner",
        "missing_access_policy",
    ]


def test_governance_check_passes_for_governed_publish() -> None:
    @phlo.contract(
        table="gold.customer_health",
        owner="data-platform",
        freshness_hours=6,
        lifecycle="production",
    )
    def customer_health_contract() -> None:
        return None

    @phlo.publish(table="gold.customer_health", owner="data-platform")
    def publish_customer_health() -> None:
        return None

    @phlo.access(table="gold.customer_health", roles=["sales_read"])
    def customer_health_access() -> None:
        return None

    result = CliRunner().invoke(governance_group, ["check", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    _assert_ok_payload(payload)


def test_governance_export_emits_read_model() -> None:
    @phlo.publish(table="gold.customer_health", owner="data-platform")
    def publish_customer_health() -> None:
        return None

    result = CliRunner().invoke(governance_group, ["export", "--json"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["tables"][0]["table"] == "gold.customer_health"
    assert payload["tables"][0]["published"] is True


def test_governance_check_imports_declaration_module(tmp_path: Path) -> None:
    workflow_file = tmp_path / "customer_health_flow.py"
    workflow_file.write_text(
        """
import phlo

@phlo.contract(
    table="gold.customer_health",
    owner="data-platform",
    freshness_hours=6,
    lifecycle="production",
)
def customer_health_contract():
    pass

@phlo.publish(table="gold.customer_health", owner="data-platform")
def publish_customer_health():
    pass

@phlo.access(table="gold.customer_health", roles=["sales_read"])
def customer_health_access():
    pass
""",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        governance_group,
        ["check", "--json", "--module", str(workflow_file)],
    )

    assert result.exit_code == 0
    _assert_ok_payload(json.loads(result.output))


def test_governance_check_with_module_clears_previous_declarations(tmp_path: Path) -> None:
    @phlo.publish(table="gold.leaked_table")
    def leaked_publish() -> None:
        return None

    workflow_file = tmp_path / "customer_health_flow.py"
    workflow_file.write_text(
        """
import phlo

@phlo.publish(table="gold.customer_health", owner="data-platform")
def publish_customer_health():
    pass

@phlo.access(table="gold.customer_health", roles=["sales_read"])
def customer_health_access():
    pass
""",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        governance_group,
        ["check", "--json", "--module", str(workflow_file)],
    )

    assert result.exit_code == 0
    _assert_ok_payload(json.loads(result.output))


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workflow: str) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "governed_orders.py").write_text(workflow, encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_WORKFLOWS_PATH", raising=False)
    monkeypatch.delenv("WORKFLOWS_PATH", raising=False)


UNOWNED = """
import phlo

@phlo.publish(table="marts.orders", audience=["everyone"])
def orders():
    pass
"""


def test_governance_check_reads_the_projects_own_workflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, UNOWNED)

    result = CliRunner().invoke(governance_group, ["check"])

    assert result.exit_code == 1
    assert "marts.orders is published but has no owner" in result.output


def test_governance_check_fails_when_a_workflow_does_not_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, "raise RuntimeError('broken workflow')\n")

    result = CliRunner().invoke(governance_group, ["check"])

    assert result.exit_code != 0
    assert "passed" not in result.output


def test_governance_check_says_when_there_was_nothing_to_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, "")

    result = CliRunner().invoke(governance_group, ["check"])

    assert result.exit_code == 0
    assert result.output.startswith("Nothing to check")


def test_dataset_list_reads_the_projects_own_workflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, UNOWNED)

    result = CliRunner().invoke(cli, ["dataset", "list", "--store-mode", "memory", "--json"])

    assert result.exit_code == 0, result.output
    datasets = json.loads(result.output)["data"]["datasets"]
    assert [dataset["table_id"] for dataset in datasets] == ["marts.orders"]


def test_governance_check_bad_module_is_clean_error(tmp_path: Path) -> None:
    workflow_file = tmp_path / "bad_flow.py"
    workflow_file.write_text("def broken(:\n", encoding="utf-8")

    result = CliRunner().invoke(
        governance_group,
        ["check", "--json", "--module", str(workflow_file)],
    )

    assert result.exit_code == 1
    assert "Could not load governance module" in result.output
    assert "Traceback" not in result.output


def test_governance_check_missing_module_is_clean_error() -> None:
    result = CliRunner().invoke(governance_group, ["check", "--module", "no_such.workflow"])

    assert result.exit_code == 1
    assert "Could not load governance module: no_such.workflow" in result.output


def test_governance_group_is_registered_on_root_cli() -> None:
    result = CliRunner().invoke(cli, ["governance", "check", "--json"])

    assert result.exit_code == 0
    _assert_ok_payload(json.loads(result.output)["data"])
