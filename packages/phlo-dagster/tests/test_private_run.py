"""A run on a private copy: only assets that keep to it, and no trace in the project's Dagster."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import dagster as dg
import pytest
from phlo.capabilities import AssetSpec, CheckResult, MaterializeResult, RunSpec
from phlo.capabilities.interfaces import PrivateRunOrchestrator
from phlo.capabilities.specs import AssetCheckSpec, RunGroupResult, RunGroupSpec

from phlo_dagster import adapter, private_run, private_run_child

REF = "try-orders-1-20261222120000"


@pytest.fixture(autouse=True)
def _private_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_PRIVATE_RUN", "true")


def _run(assets: list[AssetSpec]) -> list[dict[str, Any]]:
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=assets, checks=[], resources=[]
    )
    result = definitions.resolve_implicit_global_asset_job_def().execute_in_process(
        tags={"phlo/ref": REF}, raise_on_error=False
    )
    steps: dict[str, list[str]] = {}
    for step in {event.step_key for event in result.all_events if event.step_key}:
        steps[step] = [spec.key for spec in assets if len(assets) == 1 or spec.run.group] or [step]
    return private_run_child.summarize([spec.key for spec in assets], result.all_events, steps)


def _asset(key: str, fn: Any, *, private: bool = True, group: Any = None, **kwargs: Any):
    return AssetSpec(
        key=key,
        group=None,
        description=None,
        tags={"phlo/private_run": "supported"} if private else {},
        run=RunSpec(fn=fn, group=group),
        **kwargs,
    )


def test_the_adapter_declares_the_capability() -> None:
    assert isinstance(adapter.DagsterOrchestratorAdapter(), PrivateRunOrchestrator)


def test_wap_does_not_apply_to_a_private_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """With WAP on, a run outside a WAP batch is refused; a try is never published, so it runs."""
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True),
    )
    (outcome,) = _run([_asset("orders", lambda runtime: [MaterializeResult(status="success")])])
    assert (outcome["status"], outcome["error"]) == ("success", None)


def test_an_asset_that_did_not_declare_support_never_runs() -> None:
    asset = _asset("orders", lambda runtime: pytest.fail("It ran"), private=False)
    (outcome,) = _run([asset])
    assert outcome["status"] == "failed"
    assert "cannot run on a private copy" in outcome["error"]


def test_a_run_tag_alone_does_not_make_a_run_private(monkeypatch: pytest.MonkeyPatch) -> None:
    """Anyone can tag a run with a try's ref; that must not get past approval and WAP."""
    monkeypatch.delenv("PHLO_PRIVATE_RUN")
    (outcome,) = _run([_asset("orders", lambda runtime: pytest.fail("It ran"))])
    assert outcome["status"] == "failed"
    assert "only through `phlo try run`" in outcome["error"]


def test_the_child_runs_namespaced_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo_dagster.framework import definitions

    assets = [
        _asset("sales.orders", lambda runtime: [MaterializeResult(status="success")]),
        _asset("sales.other", lambda runtime: pytest.fail("Not asked for")),
    ]
    defs = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=assets, checks=[], resources=[]
    )
    monkeypatch.setattr(definitions, "defs", defs)

    result = private_run_child._execute({"assets": ["sales.orders"], "ref": REF, "partition": None})

    assert [(item["key"], item["status"]) for item in result["assets"]] == [
        ("sales.orders", "success")
    ]


def test_each_model_of_a_group_ends_with_its_own_error() -> None:
    def run(_runtime: Any, _selected: frozenset[str]) -> RunGroupResult:
        return RunGroupResult(
            {
                "shop.good": [MaterializeResult(status="success")],
                "shop.bad": [
                    CheckResult("unique", "shop.bad", passed=False, severity="error"),
                    MaterializeResult(status="failure"),
                ],
            },
            error="the whole log of the build",
        )

    group = RunGroupSpec(name="models", fn=run)
    assets = [
        _asset("shop.good", None, group=group),
        _asset("shop.bad", None, group=group, checks=[AssetCheckSpec("unique", "shop.bad")]),
        _asset("shop.after", None, group=group, deps=["shop.bad"]),
    ]

    good, bad, after = _run(assets)

    assert (good["status"], after["status"]) == ("success", "skipped")
    assert (bad["status"], bad["failed_checks"]) == ("failed", ["unique"])
    assert "whole log" not in bad["error"]


def test_the_child_process_is_told_what_kind_of_run_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def child(command: list[str], *, env: dict[str, str], **_: Any) -> Any:
        request, result = map(Path, command[-2:])
        seen.update(json.loads(request.read_text()), env=env)
        asset = {
            "key": "orders",
            "status": "failed",
            "duration_seconds": None,
            "error": "no",
            "failed_checks": ["unique"],
        }
        payload = {
            "run_id": "r1",
            "partition": "2026-12-21",
            "assets": [asset],
            "error": None,
            "next_scheduled": "2026-12-23T02:00:00+00:00",
        }
        result.write_text(json.dumps(payload))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(private_run.subprocess, "run", child)
    result = private_run.run_privately(["orders"], ref=REF, partition="2026-12-21")

    assert (seen["assets"], seen["ref"], seen["partition"]) == (["orders"], REF, "2026-12-21")
    assert seen["env"]["PHLO_PRIVATE_RUN"] == "true"
    assert seen["env"]["PHLO_AUTO_REFRESH_CONTRACTS"] == "0"
    assert result.assets[0].failed_checks == ("unique",)
    assert result.next_scheduled == datetime(2026, 12, 23, 2, tzinfo=UTC)


def test_a_child_that_dies_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        private_run.subprocess,
        "run",
        lambda command, **_: subprocess.CompletedProcess(command, 1, "ImportError: no shop\n", ""),
    )
    with pytest.raises(RuntimeError, match="ImportError: no shop"):
        private_run.run_privately(["orders"], ref=REF)


def test_only_a_try_ref_is_accepted() -> None:
    with pytest.raises(ValueError, match="not a private copy"):
        private_run.run_privately(["orders"], ref="main")


def test_the_next_scheduled_run_counts_only_running_schedules(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    (tmp_path / "dagster.yaml").write_text("telemetry:\n  enabled: false\n")

    @dg.asset
    def orders() -> None: ...

    @dg.asset
    def other() -> None: ...

    def schedule(name: str, asset: Any, hour: int, *, on: bool = True) -> dg.ScheduleDefinition:
        return dg.ScheduleDefinition(
            job=dg.define_asset_job(f"{name}_job", selection=[asset]),
            cron_schedule=f"0 {hour} * * *",
            name=name,
            default_status=dg.DefaultScheduleStatus.RUNNING
            if on
            else dg.DefaultScheduleStatus.STOPPED,
        )

    repository = dg.Definitions(
        assets=[orders, other],
        schedules=[
            schedule("nightly", orders, 2),
            schedule("paused", orders, 1, on=False),
            schedule("unrelated", other, 0),
        ],
    ).get_repository_def()
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)

    found = private_run_child.next_scheduled_run(repository, {dg.AssetKey("orders")}, now)

    assert found == datetime(2026, 12, 23, 2, tzinfo=UTC)
