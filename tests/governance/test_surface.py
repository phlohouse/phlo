"""Tests for build_governance_surface.

Verifies the surface derives complete governed tables from contract,
publish, access, and observe declarations, merges repeated observations
deterministically, and emits coded warnings (ungoverned published tables,
PII contracts without column policy, orphaned access policies) that fail
the check result.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

import phlo
from phlo.capabilities import AssetSpec, get_capability_registry
from phlo.config.env import use_project_root
from phlo.governance import build_governance_surface
from phlo.helpers.publishing import governance_publish_readiness

pytestmark = pytest.mark.core_regression


@pytest.fixture(autouse=True)
def _clear_flow_declarations() -> Iterator[None]:
    phlo.clear_flow_declarations()
    yield
    phlo.clear_flow_declarations()


def test_surface_derives_complete_table_from_existing_declarations() -> None:
    @phlo.contract(
        table="gold.customer_health",
        owner="data-platform",
        consumers=["cs", phlo.Consumer(name="sales", contact="sales@example.com")],
        pii=True,
        freshness_hours=6,
        lifecycle="production",
    )
    def customer_health_contract() -> None:
        return None

    @phlo.publish(
        table="gold.customer_health",
        audience=["cs", "sales"],
        owner="data-platform",
        freshness_hours=6,
    )
    def publish_customer_health() -> None:
        return None

    @phlo.access(
        table="gold.customer_health",
        roles=["cs_read", "sales_read"],
        pii_columns=["email"],
        policy="read",
    )
    def customer_health_access() -> None:
        return None

    @phlo.observe(table="gold.customer_health", freshness_hours=6)
    def customer_health_observe() -> None:
        return None

    surface = build_governance_surface()

    assert surface.warning_count == 0
    assert surface.table("gold.customer_health").to_read_model() == {
        "table": "gold.customer_health",
        "owner": "data-platform",
        "lifecycle": "production",
        "pii": True,
        "published": True,
        "audience": ["cs", "sales"],
        "consumers": [
            {"name": "cs", "contact": None, "usage": None},
            {"name": "sales", "contact": "sales@example.com", "usage": None},
        ],
        "sla": {
            "freshness_hours": 6,
        },
        "access_policies": [
            {
                "key": "access_gold_customer_health",
                "roles": ["cs_read", "sales_read"],
                "pii_columns": ["email"],
                "policy": "read",
                "metadata": {},
            }
        ],
        "observability": {
            "freshness_hours": 6,
            "row_count_change": {},
            "checks": ["freshness_hours"],
        },
        "classifications": [],
        "warnings": [],
    }


def test_surface_warns_when_published_table_is_not_governed() -> None:
    @phlo.publish(table="gold.customer_health", audience=["sales"])
    def publish_customer_health() -> None:
        return None

    surface = build_governance_surface()

    assert [warning.code for warning in surface.warnings] == [
        "missing_owner",
        "missing_access_policy",
    ]
    assert surface.to_check_result()["ok"] is False


def test_surface_warns_when_pii_contract_has_no_pii_column_policy() -> None:
    @phlo.contract(
        table="gold.customer_health",
        owner="data-platform",
        pii=True,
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

    surface = build_governance_surface()

    assert [warning.code for warning in surface.warnings] == ["missing_pii_column_policy"]


def test_surface_warns_for_access_policy_without_table_declaration() -> None:
    @phlo.access(table="gold.orphaned", roles=["analyst"])
    def orphaned_access() -> None:
        return None

    surface = build_governance_surface()

    assert surface.table("gold.orphaned").published is False
    assert [warning.code for warning in surface.warnings] == ["access_policy_without_table"]


def test_surface_merges_multiple_observe_declarations() -> None:
    @phlo.observe(table="gold.customer_health", freshness_hours=6)
    def customer_health_freshness() -> None:
        return None

    @phlo.observe(table="gold.customer_health", row_count_change={"warn": 0.2})
    def customer_health_volume() -> None:
        return None

    surface = build_governance_surface()

    assert surface.table("gold.customer_health").observability.to_read_model() == {
        "freshness_hours": 6,
        "row_count_change": {"warn": 0.2},
        "checks": ["freshness_hours", "row_count_change"],
    }


def test_surface_read_model_is_deterministic() -> None:
    @phlo.publish(table="z.table", owner="team-z")
    def publish_z() -> None:
        return None

    @phlo.publish(table="a.table", owner="team-a")
    def publish_a() -> None:
        return None

    surface = build_governance_surface()

    assert [table["table"] for table in surface.to_read_model()["tables"]] == [
        "a.table",
        "z.table",
    ]


def test_an_owner_and_a_limit_named_in_the_projects_files_count(tmp_path: Path) -> None:
    @phlo.publish(table="gold.sales", audience=["cs"])
    def publish_sales() -> None:
        return None

    @phlo.contract(table="dlt_orders", owner="data-platform")
    def orders_contract() -> None:
        return None

    get_capability_registry().register(
        "asset",
        AssetSpec(
            key="dlt_orders",
            group=None,
            description=None,
            metadata={"phlo/relation": "raw.orders"},
        ),
    )
    folder = tmp_path / "descriptions"
    folder.mkdir()
    (folder / "gold.sales.yml").write_text("table: gold.sales\nowner: finance\n")
    (folder / "raw.orders.yml").write_text("table: raw.orders\nowner: sales\nfreshness_hours: 26\n")

    with use_project_root(tmp_path):
        surface = build_governance_surface()

    assert surface.table("gold.sales").owner == "finance"
    # The declaration names the asset, and the file its table.
    assert surface.table("dlt_orders").owner == "sales"
    assert surface.table("dlt_orders").sla == {"freshness_hours": 26}
    assert "missing_owner" not in {warning.code for warning in surface.warnings}


def test_the_owner_of_the_asset_counts_when_no_declaration_names_one(tmp_path: Path) -> None:
    @phlo.publish(table="gold.sales", audience=["cs"])
    def publish_sales() -> None:
        return None

    @phlo.contract(table="gold.orders", owner="data-platform")
    def orders_contract() -> None:
        return None

    for name in ("sales", "orders"):
        get_capability_registry().register(
            "asset",
            AssetSpec(
                key=name,
                group=None,
                description=None,
                metadata={"phlo/relation": f"gold.{name}", "owner": "finance"},
            ),
        )

    with use_project_root(tmp_path):
        surface = build_governance_surface()

    assert surface.table("gold.sales").owner == "finance"
    assert surface.table("gold.orders").owner == "data-platform"
    assert "missing_owner" not in {warning.code for warning in surface.warnings}


def test_declarations_that_name_the_asset_and_its_table_are_about_one_table(tmp_path: Path) -> None:
    get_capability_registry().register(
        "asset",
        AssetSpec(
            key="dlt_visits",
            group=None,
            description=None,
            metadata={"phlo/relation": "raw.visits"},
        ),
    )

    @phlo.contract(table="dlt_visits", owner="clinic")
    @phlo.access(table="raw.visits", roles=["analyst"])
    @phlo.publish(table="raw.visits", audience=["analytics"])
    def visits() -> None:
        return None

    with use_project_root(tmp_path):
        surface = build_governance_surface()

        assert surface.warnings == ()
        assert list(surface.tables) == ["dlt_visits"]
        found = surface.find("raw.visits")
        assert found is surface.find("dlt_visits") and found is not None
        assert found.published and found.owner == "clinic"
        assert surface.find("silver.visits") is None
        assert governance_publish_readiness("raw.visits")["ready"]
