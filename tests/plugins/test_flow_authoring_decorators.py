"""Tests for terse flow authoring decorators.

Supported decorators register provider-neutral declarations.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest

from phlo.contracts import Consumer
from phlo.helpers.testing import FakeRuntimeContext

pytestmark = [pytest.mark.core_regression, pytest.mark.filterwarnings("ignore::DeprecationWarning")]


@pytest.fixture(autouse=True)
def _clear_flow_declarations() -> Iterator[None]:
    """Declarations are process-global; leaving them behind leaks owners into
    later tests in the same worker (an Observatory dataset test saw this
    module's gold.orders contract)."""
    import phlo

    yield
    phlo.clear_flow_declarations()


def test_publish_accepts_source_dependencies() -> None:
    """Publish deps should use dbt-style source relation asset keys."""
    import phlo

    phlo.clear_publish_assets()

    @phlo.publish(
        table="gold.orders",
        depends_on=[phlo.source("raw", "orders", discover=False)],
    )
    def orders_publish() -> str:
        return "gold.orders"

    assets = phlo.get_publish_assets()

    assert orders_publish() == "gold.orders"
    assert assets[0].deps == ["raw.orders"]


def test_observe_preserves_mixed_string_and_relation_dependencies() -> None:
    """Existing string dependencies should compose with logical references."""
    import phlo

    phlo.clear_observe_assets()

    @phlo.observe(
        table="gold.orders",
        depends_on=[
            "legacy.asset",
            phlo.ref("fct_orders", discover=False),
            phlo.source("raw", "orders", discover=False),
        ],
    )
    def orders_observe() -> None:
        return None

    assets = phlo.get_observe_assets()

    assert orders_observe() is None
    assert assets[0].deps == ["legacy.asset", "fct_orders", "raw.orders"]


def test_flow_run_rejects_unsupported_callable_signatures() -> None:
    """Runtime execution should fail clearly for ambiguous decorator callables."""
    from phlo._flow_authoring import build_run

    def needs_two_parameters(context: FakeRuntimeContext, extra: str) -> str:
        return f"{context.partition_key}:{extra}"

    def needs_keyword_only_parameter(*, ds: str) -> str:
        return ds

    for fn in [needs_two_parameters, needs_keyword_only_parameter]:
        run = build_run(fn)

        with pytest.raises(
            TypeError, match="must accept either no parameters or one context parameter"
        ):
            list(run.fn(FakeRuntimeContext(partition_key="2026-05-18")))


def test_publish_registers_dataset_surface() -> None:
    """Publish should mark curated tables as Dataset surfaces."""
    import phlo

    phlo.clear_publish_assets()

    @phlo.publish(
        table="gold.customer_health",
        audience=["cs", "sales"],
        owner="revops",
        freshness_hours=6,
        depends_on=["silver.customers"],
    )
    def customer_health() -> str:
        return "gold.customer_health"

    assets = phlo.get_publish_assets()

    assert customer_health() == "gold.customer_health"
    assert len(assets) == 1
    assert assets[0].key == "publish_gold_customer_health"
    assert assets[0].deps == ["silver.customers"]
    assert assets[0].kinds == {"publish", "dataset"}
    assert assets[0].tags["asset_type"] == "publish"
    assert assets[0].metadata["table"] == "gold.customer_health"
    assert assets[0].metadata["audience"] == ["cs", "sales"]
    assert assets[0].metadata["freshness_hours"] == 6
    assert assets[0].metadata["owner"] == "revops"


def test_observe_registers_operational_check_surface() -> None:
    """Observe should register operational health checks separately from quality rules."""
    import phlo

    phlo.clear_observe_assets()

    @phlo.observe(
        table="bronze.events",
        freshness_hours=2,
        row_count_change={"warn": 0.3, "fail": 0.6},
        depends_on=["bronze.events"],
    )
    def events_observability() -> None:
        return None

    assets = phlo.get_observe_assets()

    assert events_observability() is None
    assert len(assets) == 1
    assert assets[0].key == "observe_bronze_events"
    assert assets[0].deps == ["bronze.events"]
    assert assets[0].kinds == {"observe", "operational_check"}
    assert assets[0].tags["asset_type"] == "observe"
    assert assets[0].metadata["table"] == "bronze.events"
    assert assets[0].metadata["freshness_hours"] == 2
    assert assets[0].metadata["row_count_change"] == {"warn": 0.3, "fail": 0.6}
    assert [check.name for check in assets[0].checks] == [
        "freshness_hours",
        "row_count_change",
    ]


def test_contract_registers_governance_contract() -> None:
    """Contract should declare ownership and lifecycle metadata once."""
    import phlo

    phlo.clear_contract_specs()

    @phlo.contract(
        table="gold.customer_health",
        owner="data-platform",
        consumers=["cs", Consumer(name="sales", contact="sales@example.com")],
        pii=True,
        freshness_hours=6,
        lifecycle="production",
    )
    def customer_health_contract() -> None:
        return None

    contracts = phlo.get_contract_specs()

    assert customer_health_contract() is None
    assert len(contracts) == 1
    assert contracts[0].key == "contract_gold_customer_health"
    assert contracts[0].table == "gold.customer_health"
    assert contracts[0].owner == "data-platform"
    assert contracts[0].pii is True
    assert contracts[0].lifecycle == "production"
    assert contracts[0].consumers == [
        {"name": "cs", "contact": None, "usage": None},
        {"name": "sales", "contact": "sales@example.com", "usage": None},
    ]
    assert contracts[0].sla == {
        "freshness_hours": 6,
        "quality_threshold": 1.0,
        "max_failures": None,
        "notify": None,
    }


def test_access_registers_access_policy() -> None:
    """Access should declare intended access policy for a table."""
    import phlo

    phlo.clear_access_policies()

    @phlo.access(
        table="gold.customer_health",
        roles=["cs_read", "sales_read"],
        pii_columns=["email"],
        policy="read",
    )
    def customer_health_access() -> None:
        return None

    policies = phlo.get_access_policies()

    assert customer_health_access() is None
    assert len(policies) == 1
    assert policies[0].key == "access_gold_customer_health"
    assert policies[0].table == "gold.customer_health"
    assert policies[0].roles == ["cs_read", "sales_read"]
    assert policies[0].pii_columns == ["email"]
    assert policies[0].policy == "read"


def test_top_level_exports_lazy_load_new_authoring_surfaces() -> None:
    """Top-level phlo exports should expose the new decorators lazily."""
    import phlo

    for name in [
        "phlo.publish",
        "phlo.observe",
    ]:
        sys.modules.pop(name, None)

    assert callable(phlo.publish)
    assert callable(phlo.observe)
    assert callable(phlo.contract)
    assert callable(phlo.access)


def test_governance_metadata_decorators_do_not_warn() -> None:
    """Supported governance decorators do not emit deprecation warnings."""
    import warnings

    import phlo

    phlo.clear_publish_assets()
    phlo.clear_observe_assets()
    phlo.clear_contract_specs()
    phlo.clear_access_policies()

    with warnings.catch_warnings():
        warnings.simplefilter("error")

        @phlo.publish(table="gold.orders")
        def _publish() -> str:
            return "gold.orders"

        @phlo.observe(table="bronze.events")
        def _observe() -> None:
            return None

        @phlo.contract(table="gold.orders", owner="data-platform")
        def _contract() -> None:
            return None

        @phlo.access(table="gold.orders", roles=["cs_read"])
        def _access() -> None:
            return None

    assert len(phlo.get_publish_assets()) == 1
    assert len(phlo.get_observe_assets()) == 1
    assert len(phlo.get_contract_specs()) == 1
    assert len(phlo.get_access_policies()) == 1
