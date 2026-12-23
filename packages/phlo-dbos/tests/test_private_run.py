"""A run on a private copy: an ordinary launch that leaves no trace in the project's run database."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities.asset_roles import PRIVATE_RUN_TAG, SUPPORTED
from phlo.capabilities.interfaces import PrivateRunOrchestrator
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, CheckResult, PartitionSpec

from phlo_dbos import private_run
from phlo_dbos.adapter import DbosOrchestratorAdapter
from phlo_dbos.schedules import schedule_job, stopped_cursor

REF = "try-orders-1-20261222120000"
pytestmark = pytest.mark.usefixtures("shop")


@pytest.fixture(autouse=True)
def _private_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_PRIVATE_RUN", "true")


@pytest.fixture
def model(asset) -> Any:
    """Makes assets that keep to the ref of their run."""

    def make(*args: Any, **kwargs: Any) -> AssetSpec:
        spec = asset(*args, **kwargs)
        spec.tags[PRIVATE_RUN_TAG] = SUPPORTED
        return spec

    return make


def _try(shop: Any, monkeypatch: Any, *keys: str, partition: str | None = None) -> dict[str, Any]:
    monkeypatch.setattr("phlo_dbos.project.load_project", lambda: shop.project)
    monkeypatch.setattr(private_run, "get_settings", lambda: shop.settings)
    return private_run._execute({"assets": list(keys), "ref": REF, "partition": partition})


def _states(answer: dict[str, Any]) -> dict[str, str]:
    return {item["key"]: item["status"] for item in answer["assets"]}


def test_the_adapter_declares_the_capability() -> None:
    assert isinstance(DbosOrchestratorAdapter(), PrivateRunOrchestrator)


def test_assets_run_on_the_copy_and_the_run_database_never_hears_of_it(
    shop, model, monkeypatch
) -> None:
    refs = []
    shop.add(
        model("orders", body=lambda runtime: refs.append(runtime.routing.ref)),
        model("totals", ("orders",), body=lambda runtime: refs.append(runtime.routing.ref)),
    )

    answer = _try(shop, monkeypatch, "orders", "totals")

    assert _states(answer) == {"orders": "success", "totals": "success"}
    assert refs == [REF, REF]
    assert answer["partition"] is None
    assert answer["error"] is None
    assert shop.store.latest_assets() == {}
    assert shop.store.loads() == []


def test_a_failure_says_why_and_leaves_out_what_reads_it(shop, model, monkeypatch) -> None:
    def broken(_runtime: Any) -> None:
        raise ValueError("no such column")

    alerts: list[Any] = []
    monkeypatch.setattr("phlo_dbos.reporting.send", alerts.append)
    shop.add(model("orders", body=broken), model("totals", ("orders",)))

    answer = _try(shop, monkeypatch, "orders", "totals")

    assert _states(answer) == {"orders": "failed", "totals": "skipped"}
    assert "no such column" in answer["assets"][0]["error"]
    assert answer["assets"][1]["error"] is None
    assert alerts == []


def test_a_failed_check_is_named(shop, model, monkeypatch) -> None:
    check = AssetCheckSpec(
        name="unique",
        asset_key="orders",
        fn=lambda _runtime: CheckResult(check_name="unique", asset_key="orders", passed=False),
        blocking=True,
        description=None,
    )
    shop.add(model("orders", checks=(check,)))

    [orders] = _try(shop, monkeypatch, "orders")["assets"]

    assert orders["status"] == "failed"
    assert orders["failed_checks"] == ["unique"]


def test_an_asset_that_does_not_keep_to_the_ref_is_refused(shop, asset, monkeypatch) -> None:
    ran = []
    shop.add(asset("export", body=ran.append))

    [export] = _try(shop, monkeypatch, "export")["assets"]

    assert "cannot run on a private copy" in export["error"]
    assert ran == []


def test_a_try_ref_in_an_ordinary_process_is_refused(shop, model, monkeypatch) -> None:
    """Anyone can set a run tag; only phlo starts the process of a try."""
    monkeypatch.delenv("PHLO_PRIVATE_RUN")
    shop.add(model("orders"))

    [orders] = _try(shop, monkeypatch, "orders")["assets"]

    assert "only through `phlo try run`" in orders["error"]


def test_write_audit_publish_does_not_apply(shop, model, monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    shop.add(model("orders"))

    assert _states(_try(shop, monkeypatch, "orders")) == {"orders": "success"}


def test_partitioned_assets_run_for_the_latest_complete_day(shop, model, monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.orchestrators.partition_keys.last_daily_partition_key", lambda: "2026-12-21"
    )
    built = []
    shop.add(
        model(
            "orders",
            body=lambda runtime: built.append(runtime.partition_key),
            partitions=PartitionSpec(kind="daily"),
        ),
        model("totals", ("orders",)),
    )

    assert _try(shop, monkeypatch, "orders", "totals")["partition"] == "2026-12-21"
    assert _try(shop, monkeypatch, "orders", partition="2026-12-01")["partition"] == "2026-12-01"
    assert built == ["2026-12-21", "2026-12-01"]
    with pytest.raises(SystemExit, match="none of the assets are partitioned"):
        _try(shop, monkeypatch, "totals", partition="2026-12-01")


def test_an_unknown_asset_is_named(shop, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="does not have orders"):
        _try(shop, monkeypatch, "orders")


def test_the_next_scheduled_run_leaves_out_stopped_schedules(shop, model) -> None:
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    shop.add(model("orders", cron="0 2 * * *"), model("totals", cron="0 1 * * *"), model("log"))

    def due(*keys: str) -> datetime | None:
        return private_run.next_scheduled_run(shop.project, keys, shop.settings, now)

    assert due("orders", "totals", "log") == datetime(2026, 12, 23, 1, tzinfo=UTC)
    assert due("log") is None
    shop.store.set_cursor(stopped_cursor(schedule_job("0 1 * * *")), True)
    assert due("orders", "totals") == datetime(2026, 12, 23, 2, tzinfo=UTC)
    assert due("totals") is None


def test_models_built_together_report_their_own_time() -> None:
    row = {
        "asset": "orders",
        "state": "success",
        "started_at": 10.0,
        "finished_at": 19.0,
        "error": None,
        "result": {"materializations": [{"metadata": {"transform_duration_ms": 250}}]},
    }
    [timed] = private_run.summarise(["orders"], [row])
    [whole] = private_run.summarise(["orders"], [{**row, "result": None}])
    assert (timed["duration_seconds"], whole["duration_seconds"]) == (0.25, 9.0)


def test_a_check_without_a_table_to_look_at_is_not_named() -> None:
    row = {
        "asset": "orders",
        "state": "failed",
        "started_at": 1.0,
        "finished_at": 2.0,
        "error": "Table with name order does not exist",
        "result": {
            "checks": [
                {"check": "unique", "passed": False, "metadata": {"not_run": True}},
                {"check": "not_null", "passed": False, "metadata": {}},
            ]
        },
    }
    [orders] = private_run.summarise(["orders"], [row])
    assert orders["failed_checks"] == ["not_null"]
