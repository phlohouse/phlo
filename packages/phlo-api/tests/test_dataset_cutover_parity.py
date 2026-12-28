"""Cross-surface Dataset parity tests.

CLI, Governance, and phlo-api must agree on one canonical Dataset
projection: identical identity, owner, classifications, controls and
evidence, readiness reasons in the evaluator's order, and publication
state. Each test drives the CLI (``phlo dataset inspect --json``, ``phlo
governance check --json``) and the Observatory API (profile ``canonical``,
``/actions`` dispatch) against the same explicit memory-mode store in one
process and asserts equality of the projections.
"""

from __future__ import annotations

import json

import phlo
import pytest
from click.testing import CliRunner
from phlo.cli.commands.dataset import dataset_group
from phlo.cli.commands.governance import governance_group
from security_test_support import authenticated_client  # noqa: F401


@pytest.fixture()
def _declared_orders():
    """Isolate one fully declared gold.orders contract from other test modules."""
    phlo.clear_flow_declarations()

    @phlo.contract(
        table="gold.orders",
        owner="analytics",
        metadata={"classification": "internal"},
    )
    def _orders_contract() -> None:
        return None

    yield
    phlo.clear_flow_declarations()


def _cli_projection(tmp_path, dataset_id: str = "gold.orders") -> dict:
    from phlo_api.observatory_api import observatory

    observatory._clear_read_model_cache()
    result = CliRunner().invoke(
        dataset_group,
        ["inspect", dataset_id, "--json", "--store-mode", "memory"],
        env={"PHLO_PROJECT_PATH": str(tmp_path)},
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["data"]


def test_v1_dataset_inventory_matches_core_declarations(
    tmp_path, monkeypatch: pytest.MonkeyPatch, _declared_orders
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_DATASET_STATE_STORE", "memory")
    expected = _cli_projection(tmp_path)
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    (workflows / "invoices.py").write_text(
        "import phlo\n"
        "@phlo.contract(table='gold.invoices', owner='billing')\n"
        "def invoices_contract(): pass\n"
        "from phlo.capabilities import AssetSpec, register_capability\n"
        "register_capability('asset', AssetSpec(key='make_invoices', group=None,\n"
        "    description=None, metadata={'phlo/relation': 'gold.invoices'}))\n",
        encoding="utf-8",
    )
    client = authenticated_client("admin")
    response = client.get("/api/v1/datasets")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "scope": "project",
        "source": "core_dataset_authority",
        # Beside what the core says, what makes the table, whose owner can be named.
        "items": [
            _cli_projection(tmp_path, "gold.invoices") | {"asset_id": "make_invoices"},
            expected | {"asset_id": None},
        ],
        "truncated": False,
    }
    assert client.get("/api/v1/datasets?env=staging").status_code == 400
    assert client.get("/api/v1/datasets?limit=501").status_code == 422


def test_governance_check_datasets_section_matches_cli_projection(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    _declared_orders,
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    cli_projection = _cli_projection(tmp_path)

    result = CliRunner().invoke(
        governance_group,
        ["check", "--json"],
        env={"PHLO_PROJECT_PATH": str(tmp_path)},
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["datasets"]["available"] is True
    section = next(
        item for item in payload["datasets"]["datasets"] if item["dataset_id"] == "gold.orders"
    )
    assert section == cli_projection
