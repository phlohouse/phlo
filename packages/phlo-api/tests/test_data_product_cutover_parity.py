"""Cross-surface data product parity tests.

CLI, Governance, and phlo-api must agree on one canonical data product
projection: identical identity, owner, classifications, controls and
evidence, readiness reasons in the evaluator's order, and publication
state. Each test drives the CLI (``phlo products inspect --json``, ``phlo
governance check --json``) and the Observatory API (profile ``canonical``,
``/actions`` dispatch) against the same explicit memory-mode store in one
process and asserts equality of the projections.
"""

from __future__ import annotations

import json

import phlo
import pytest
from click.testing import CliRunner
from phlo.cli.commands.governance import governance_group
from phlo.cli.commands.products import products_group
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


def _cli_projection(tmp_path, product_id: str = "gold.orders") -> dict:
    from phlo_api.observatory_api import observatory

    observatory._clear_read_model_cache()
    result = CliRunner().invoke(
        products_group,
        ["inspect", product_id, "--json", "--store-mode", "memory"],
        env={"PHLO_PROJECT_PATH": str(tmp_path)},
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["data"]


def test_v1_data_product_inventory_matches_core_declarations(
    tmp_path, monkeypatch: pytest.MonkeyPatch, _declared_orders
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_DATA_PRODUCT_STATE_STORE", "memory")
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        '{"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}',
    )
    expected = _cli_projection(tmp_path)
    pipelines = tmp_path / "domains"
    pipelines.mkdir()
    (pipelines / "invoices.py").write_text(
        "import phlo\n"
        "@phlo.contract(table='gold.invoices', owner='billing')\n"
        "def invoices_contract(): pass\n"
        "from phlo.capabilities import AssetSpec, register_capability\n"
        "register_capability('asset', AssetSpec(key='make_invoices', group=None,\n"
        "    description=None, metadata={'phlo/relation': 'gold.invoices'}))\n",
        encoding="utf-8",
    )
    client = authenticated_client("admin")
    response = client.get("/api/v1/data-products/declared?env=dev")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "env": "dev",
        # Beside what the core says, what makes the table, whose owner can be named.
        "items": [
            _cli_projection(tmp_path, "gold.invoices")
            | {"asset_id": "make_invoices", "domain": None},
            expected | {"asset_id": None, "domain": None},
        ],
        "truncated": False,
    }
    assert client.get("/api/v1/data-products/declared").status_code == 422
    assert client.get("/api/v1/data-products/declared?env=dev&limit=501").status_code == 422


def test_governance_check_data_products_section_matches_cli_projection(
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
    assert payload["data_products"]["available"] is True
    section = next(
        item
        for item in payload["data_products"]["data_products"]
        if item["product_id"] == "gold.orders"
    )
    assert section == cli_projection
