"""What orchestrators store about a result is always plain JSON."""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    RunSpec,
)
from phlo.orchestrators.execution import run_asset_function
from phlo.orchestrators.results import json_safe, summarise_failed_run, summarise_results

pytestmark = pytest.mark.core_regression


class _Record(tuple):
    """A tool's own tuple that refuses to be looked into."""

    def __iter__(self):
        raise TypeError("not iterable")

    def __repr__(self) -> str:
        return "record"


def test_anything_becomes_json() -> None:
    value = {1: float("nan"), "day": date(2026, 1, 2), "seen": (1, {"a"}), "tool": _Record((1,))}
    assert json.loads(json.dumps(json_safe(value), allow_nan=False)) == {
        "1": "nan",
        "day": "2026-01-02",
        "seen": [1, ["a"]],
        "tool": "record",
    }


def test_checks_reported_before_an_asset_raises_are_kept() -> None:
    """A contract that fails is reported, and then the asset stops with an error."""

    def run(_runtime):
        yield MaterializeResult(metadata={"rows_inserted": 3})
        yield CheckResult(check_name="contract", asset_key="orders", passed=False)
        yield CheckResult(check_name="advice", asset_key=None, passed=False)
        raise ValueError("3 rows break the contract")

    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        run=RunSpec(fn=run),
        checks=[
            AssetCheckSpec(name="contract", asset_key="orders", blocking=True),
            AssetCheckSpec(name="advice", asset_key="orders", blocking=False),
        ],
    )
    runtime = SimpleNamespace(partition_key=None, run_id="run-1", tags={}, attempt=1)
    collected: list[object] = []
    with pytest.raises(Exception, match="3 rows break the contract"):
        run_asset_function(spec, runtime, collected=collected)  # type: ignore[arg-type]  # reason: stub runtime

    summary = summarise_failed_run("test", spec, runtime, collected)  # type: ignore[arg-type]  # reason: stub runtime
    assert summary is not None
    # The write is not claimed: the asset did not finish.
    assert summary["materializations"] == []
    assert [(c["asset"], c["check"], c["passed"], c["severity"]) for c in summary["checks"]] == [
        ("orders", "contract", False, "error"),
        ("orders", "advice", False, "warning"),
    ]
    assert summarise_failed_run("test", spec, runtime, collected[:1]) is None  # type: ignore[arg-type]  # reason: stub runtime


def test_what_went_wrong_with_the_asset_comes_before_its_checks() -> None:
    """A model that does not build takes its checks with it; they are not the reason."""
    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        checks=[AssetCheckSpec(name="unique", asset_key="orders", blocking=True)],
    )
    runtime = SimpleNamespace(partition_key=None, run_id="run-1", tags={}, attempt=1)
    _, failures = summarise_results(
        "test",
        spec,
        runtime,  # type: ignore[arg-type]  # reason: stub runtime
        [
            CheckResult("unique", "orders", passed=False, severity="error"),
            MaterializeResult(status="failure", metadata={"error": "There is no table order"}),
        ],
    )
    assert failures == ["There is no table order", "blocking check unique failed"]


def test_a_check_that_did_not_run_does_not_say_that_it_failed() -> None:
    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        checks=[AssetCheckSpec(name="unique", asset_key="orders", blocking=True)],
    )
    runtime: Any = SimpleNamespace(partition_key=None, run_id="run-1", tags={}, attempt=1)
    not_run = CheckResult("unique", "orders", passed=False, metadata={"not_run": True})
    failed = MaterializeResult(status="failure", metadata={"error": "There is no table order"})

    def failures(*results: object) -> list[str]:
        return summarise_results("test", spec, runtime, results)[1]

    assert failures(not_run, failed) == ["There is no table order"]
    assert failures(not_run) == ["blocking check unique did not run"]
