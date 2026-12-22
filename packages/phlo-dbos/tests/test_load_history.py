"""Loaded partitions leave one run database and arrive in another as they were."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from phlo.capabilities.load_history import AssetLoad, LoadHistory, NoLoadHistory
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunSpec,
)

from phlo_dbos import engine
from phlo_dbos.adapter import DbosOrchestratorAdapter
from phlo_dbos.read_model import DbosReadModel
from phlo_dbos.settings import get_settings

OLD = datetime(2026, 1, 3, tzinfo=UTC)


@pytest.fixture
def history(shop, monkeypatch):
    """The adapter's load history, on the project's run database."""
    _use(monkeypatch, shop.settings.database_url)
    yield DbosOrchestratorAdapter()
    get_settings.cache_clear()


@pytest.fixture
def elsewhere(shop, history, monkeypatch):
    """Give the project another run database, which does not exist yet."""
    return lambda: _use(monkeypatch, f"{shop.settings.database_url}-new")


def _use(monkeypatch, url: str) -> None:
    monkeypatch.setenv("PHLO_DBOS_DATABASE_URL", url)
    get_settings.cache_clear()


def _daily(asset, key: str) -> AssetSpec:
    return asset(key, partitions=PartitionSpec(kind="daily"))


def test_loads_move_to_a_new_database_unchanged(shop, asset, history, elsewhere):
    assert isinstance(history, LoadHistory)
    shop.add(_daily(asset, "orders"), asset("totals"))
    for days in (("2026-01-02",), ("2026-01-01", "2026-01-02")):
        assert shop.run(shop.plan("orders", partitions=days)) == "success"
    launch = shop.plan("totals")
    assert shop.run(launch) == "success"
    loads = history.list_loads()
    assert [(load.asset, load.partition) for load in loads] == [
        ("orders", "2026-01-01"),
        ("orders", "2026-01-02"),
        ("totals", None),
    ]
    assert loads[2].run_id == shop.store.runs_of(launch)[0]["run_id"]

    elsewhere()
    assert history.accept_loads(loads) == 3
    assert history.list_loads() == loads
    assert history.accept_loads(loads) == 0


def test_a_day_loaded_here_is_kept(shop, asset, history):
    shop.add(_daily(asset, "orders"))
    shop.run(shop.plan("orders", partitions=("2026-01-01",)))
    mine = history.list_loads()
    assert history.accept_loads([AssetLoad("orders", "2026-01-01", OLD, "old-run")]) == 0
    assert history.list_loads() == mine


def test_a_day_loaded_again_elsewhere_counts_from_then(shop, asset, history):
    shop.add(asset("orders"))
    shop.run(shop.plan("orders"))
    newer = AssetLoad("orders", None, datetime(2999, 1, 1, tzinfo=UTC), "their-run")
    assert history.accept_loads([newer]) == 1
    assert history.list_loads() == [newer]


def test_a_run_here_replaces_an_accepted_load(shop, asset, history):
    shop.add(asset("orders"))
    history.accept_loads([AssetLoad("orders", None, OLD, "old-run")])
    shop.run(shop.plan("orders"))
    [load] = history.list_loads()
    assert load.run_id != "old-run" and load.loaded_at > OLD


def test_a_write_counts_although_a_check_failed_after_it(shop, history):
    def build(_runtime):
        yield MaterializeResult(metadata={"rows_inserted": 3})
        yield CheckResult(check_name="contract", asset_key="orders", passed=False)

    def fail(_runtime):
        yield MaterializeResult(status="failed")

    checks = [AssetCheckSpec(name="contract", asset_key="orders")]
    shop.add(
        AssetSpec("orders", "shop", None, run=RunSpec(fn=build), checks=checks),
        AssetSpec("broken", "shop", None, run=RunSpec(fn=fail)),
    )
    assert shop.run(shop.plan("orders", "broken")) == "failed"
    assert [load.asset for load in history.list_loads()] == ["orders"]


def test_a_load_outlives_the_record_of_its_run(shop, asset, history):
    shop.add(_daily(asset, "orders"))
    first = shop.plan("orders", partitions=("2026-01-01",))
    shop.run(first)
    shop.run(shop.plan("orders", partitions=("2026-01-02",)))
    shop.store.delete_launches([first])
    assert [load.partition for load in history.list_loads()] == ["2026-01-01", "2026-01-02"]


def test_the_observatory_and_freshness_see_accepted_loads(
    shop, asset, history, elsewhere, monkeypatch
):
    shop.add(_daily(asset, "orders"))
    history.accept_loads([AssetLoad("orders", "2026-01-01", OLD, "old-run")])
    shop.run(shop.plan("orders", partitions=("2026-01-02",)))
    monkeypatch.setattr(DbosReadModel, "_read", lambda _self, work: _now(work(shop.store)))
    model = DbosReadModel()
    writes = asyncio.run(model.list_materializations([("orders",)], limit_per_asset=5))
    assert [write.partition for write in writes] == ["2026-01-02", "2026-01-01"]
    assert (writes[1].run_id, writes[1].run, writes[1].timestamp) == ("old-run", None, OLD)
    newest = asyncio.run(model.list_materializations([("orders",)], limit_per_asset=1))
    assert newest == writes[:1]
    elsewhere()
    history.accept_loads([AssetLoad("orders", "2026-01-01", OLD, None)])
    store = engine.open_store()
    assert store.last_loaded() == {"orders": OLD.timestamp()}
    store.close()


async def _now(value):
    return value


def test_a_project_that_never_ran_has_no_history(history, elsewhere):
    elsewhere()
    with pytest.raises(NoLoadHistory, match="nothing ran"):
        history.list_loads()
