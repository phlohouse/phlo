"""``@phlo.publish(approve=True)`` holds the assets that write its table."""

from __future__ import annotations

import pytest

import phlo
from phlo.capabilities import (
    AssetSpec,
    RunSpec,
    clear_all_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.execution import refuse_unapproved_publish
from phlo.orchestrators.workflows import check_publish_approvals
from phlo.wap_approval import requires_approval


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_all_capabilities()
    phlo.clear_flow_declarations()
    yield
    clear_all_capabilities()
    phlo.clear_flow_declarations()


def writer(key: str, table: str, **tags: str) -> None:
    spec = AssetSpec(
        key=key,
        group="shop",
        description=None,
        metadata={"phlo/relation": table},
        tags=tags,
        run=RunSpec(fn=lambda _: []),
    )
    register_capability("asset", spec)


def approve(table: str) -> None:
    @phlo.publish(table=table, approve=True)
    def published() -> None: ...


def held() -> list[str]:
    assets = get_capability_registry().list("asset")
    return [spec.key for spec in assets if requires_approval(spec.tags)]


@pytest.mark.parametrize("table", ["gold.revenue", "lake.gold.revenue", "revenue_model"])
def test_every_asset_that_writes_the_table_is_held(table: str) -> None:
    approve(table)
    writer("revenue_model", "gold.revenue", team="finance")
    writer("visits", "gold.visits")
    assert held() == ["revenue_model"]
    asset = get_capability_registry().list("asset")[0]
    assert asset.tags["team"] == "finance"


def test_a_held_asset_does_not_run_outside_write_audit_publish() -> None:
    writer("revenue", "gold.revenue")
    refuse_unapproved_publish(get_capability_registry().list("asset")[0])
    approve("gold.revenue")
    with pytest.raises(PhloConfigError, match="revenue is declared with approve=True"):
        refuse_unapproved_publish(get_capability_registry().list("asset")[0])


def test_a_table_without_approve_and_a_cleared_one_are_not_held() -> None:
    writer("revenue", "gold.revenue")

    @phlo.publish(table="gold.revenue")
    def published() -> None: ...

    assert held() == []
    approve("gold.revenue")
    phlo.clear_flow_declarations()
    assert held() == []


def test_an_approval_that_holds_nothing_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(
        "phlo.orchestrators.workflows.logger.warning", lambda _, table: said.append(table)
    )
    writer("revenue", "gold.revenue")
    approve("gold.revenue")
    approve("gold.nothing")
    check_publish_approvals(get_capability_registry())
    assert said == ["gold.nothing"]


def test_an_engine_that_writes_past_phlo_is_refused() -> None:
    writer("clicks", "raw.clicks", provider="kafka", asset_type="ingestion")
    writer("orders", "raw.orders", provider="dlt", asset_type="ingestion")
    approve("raw.orders")
    check_publish_approvals(get_capability_registry())
    approve("raw.clicks")
    with pytest.raises(PhloConfigError, match="clicks cannot use approve=True"):
        check_publish_approvals(get_capability_registry())
