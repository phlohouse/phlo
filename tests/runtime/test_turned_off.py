"""Assets that someone turned off: nothing starts them, and they say so when named."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import (
    AssetSpec,
    FreshnessLimitSpec,
    PartitionSpec,
    RunGroupSpec,
    RunSpec,
    WatchSpec,
)
from phlo.config.source_files import project_files
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.asset_schedules import daily_readers, with_named_limits
from phlo.orchestrators.asset_selection import SelectionError
from phlo.orchestrators.grouping import group_asset_specs
from phlo.orchestrators.pipelines import load_pipeline_specs
from phlo.orchestrators.turned_off import (
    CRON_WHEN_ON,
    is_turned_off,
    off_now,
    resolve_launch,
    still_on,
)

if TYPE_CHECKING:
    from pathlib import Path


def _nothing(_runtime: object) -> list[object]:
    return []


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "descriptions").mkdir()
    return tmp_path


def _turn_off(root: Path, table: str) -> Path:
    path = root / f"descriptions/{table.replace('/', '_')}.yml"
    path.write_text(f"table: {table}\nturned_off: true\n")
    return path


def _asset(key: str, *deps: str, table: str | None = None, **run: object) -> AssetSpec:
    return AssetSpec(
        key=key,
        group="shop",
        description=None,
        deps=list(deps),
        metadata={"phlo/relation": table} if table else {},
        run=RunSpec(fn=_nothing, **run),  # ty: ignore[invalid-argument-type]  # reason: a shorthand for the tests
    )


def _listed(*assets: AssetSpec, limits: tuple[FreshnessLimitSpec, ...] = ()) -> dict:
    registry = CapabilityRegistry()
    for asset in assets:
        registry.register("asset", asset)
    for limit in limits:
        registry.register("freshness_limit", limit)
    return {asset.key: asset for asset in registry.list("asset")}


def test_nothing_starts_or_judges_what_is_off(root: Path) -> None:
    watch = WatchSpec(fn=lambda: None, with_assets=("sales", "report"))
    assets = (
        _asset("orders", watch=watch),
        _asset("sales", "orders", table="gold.sales", cron="0 6 * * *", freshness_hours=(24, 30)),
        _asset("report", "sales", cron="0 6 * * *"),
    )
    _turn_off(root, "gold.sales")
    found = _listed(*assets, limits=(FreshnessLimitSpec("gold.sales", 4),))

    sales = found["sales"]
    assert is_turned_off(sales)
    assert (sales.run.cron, sales.run.watch, sales.run.freshness_hours) == (None, None, None)
    assert sales.metadata[CRON_WHEN_ON] == "0 6 * * *"
    # The rest goes on, without it.
    assert found["orders"].run.watch.with_assets == ("report",)
    assert found["report"].run.cron == "0 6 * * *"
    assert found["report"].deps == ["sales"]

    # A watch that is off starts nothing, and what it started does not get the project's schedule.
    (root / "phlo.yaml").write_text("name: shop\nschedules:\n  cron: 0 1 * * *\n")
    _turn_off(root, "orders")
    found = _listed(assets[0], _asset("report", "orders"))
    assert (found["orders"].run.watch, found["report"].run.cron) == (None, None)


def test_a_limit_in_the_files_is_silent_while_the_table_is_off(root: Path) -> None:
    sales = _asset("sales", freshness_hours=(1, 1), cron="0 6 * * *")
    path = _turn_off(root, "sales")
    path.write_text(path.read_text() + "freshness_hours: 2\n")
    (judged,) = with_named_limits([sales])
    assert judged.run is not None
    assert (judged.run.freshness_hours, judged.run.cron) == (None, None)
    path.write_text("table: sales\nfreshness_hours: 2\n")
    (judged,) = with_named_limits([sales])
    assert judged.run is not None
    assert (judged.run.freshness_hours, judged.run.cron) == ((2, 2), "0 6 * * *")


def test_a_wide_selection_leaves_it_out_and_its_name_is_refused(root: Path) -> None:
    _turn_off(root, "shop.sales")
    assets = list(
        _listed(
            _asset("orders"), _asset("shop/sales", "orders"), _asset("report", "shop/sales")
        ).values()
    )
    for wide in ("orders+", "+report", "group:shop", "*"):
        assert resolve_launch(wide, assets) == (["orders", "report"], ["shop/sales"])
    for named in ("shop/sales", "orders,shop/sales", "shop/sales+", "+shop/sales"):
        with pytest.raises(SelectionError, match="phlo assets on shop/sales"):
            resolve_launch(named, assets)
    with pytest.raises(SelectionError, match="turned off"):
        resolve_launch("group:shop", [asset for asset in assets if asset.key == "shop/sales"])


def test_it_is_looked_at_again_right_before_it_writes(root: Path) -> None:
    orders, sales = _asset("orders"), _asset("sales", table="gold.sales")
    assert still_on([orders, sales]) == [orders, sales]
    path = _turn_off(root, "GOLD.Sales")
    assert off_now([orders, sales]) == {"sales"}
    assert still_on([orders, sales]) == [orders]
    with pytest.raises(PhloConfigError, match="sales is turned off, so nothing runs it"):
        still_on([sales])
    path.unlink()
    assert still_on([sales]) == [sales]


def test_days_that_were_missed_are_not_loaded_into_it(root: Path) -> None:
    daily = PartitionSpec(kind="daily")
    _turn_off(root, "sales")
    assets = [
        AssetSpec(key, None, None, partitions=daily, deps=deps, run=RunSpec(fn=_nothing))
        for key, deps in (("orders", []), ("sales", ["orders"]), ("report", ["orders"]))
    ]
    assert daily_readers(["orders"], list(_listed(*assets).values())) == ["report"]


def test_it_keeps_its_own_step_beside_a_group(root: Path) -> None:
    group = RunGroupSpec(name="models", fn=lambda *_: None)  # ty: ignore[invalid-argument-type]  # reason: never run
    assets = (
        _asset("a", group=group),
        _asset("b", group=group),
        _asset("c", group=group, cron="0 6 * * *"),
        _asset("d", group=group, watch=WatchSpec(fn=lambda: None)),
    )
    before = [
        [spec.key for spec in step] for step in group_asset_specs(list(_listed(*assets).values()))
    ]
    _turn_off(root, "c")
    _turn_off(root, "d")
    after = [
        [spec.key for spec in step] for step in group_asset_specs(list(_listed(*assets).values()))
    ]
    assert before == after == [["c"], ["d"], ["a", "b"]]


def test_only_turning_it_off_makes_a_worker_load_the_project_again(root: Path) -> None:
    before = project_files(root)
    path = root / "descriptions/sales.yml"
    path.write_text("table: sales\nowner: finance\n")
    assert project_files(root) == before
    path.write_text("table: sales\nowner: finance\nturned_off: true\n")
    assert project_files(root) != before
    path.write_text("table: sales\nturned_off: false\n")
    assert project_files(root) == before


def test_a_name_that_nothing_has_is_said(root: Path, caplog: pytest.LogCaptureFixture) -> None:
    (root / "domains").mkdir()
    _turn_off(root, "slaes")
    load_pipeline_specs(root / "domains")
    assert "Nothing is turned off by this file" in caplog.text
    assert "descriptions/slaes.yml" in caplog.text
