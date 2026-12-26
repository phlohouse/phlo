"""The child process of a run on a private copy, and which assets may be in one."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from phlo.capabilities import AssetSpec
from phlo.capabilities.interfaces import PrivateRunResult
from phlo.exceptions import PhloConfigError, PhloInfrastructureError
from phlo.orchestrators import private_runs
from phlo.orchestrators.execution import verify_private_run

REF = "try-orders-1-20261222120000"


def _run(*, ref: str, partition: str | None = None) -> PrivateRunResult:
    return private_runs.run_in_child(
        "shop.child", ["orders"], ref=ref, partition=partition, orchestrator="Shop"
    )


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

    monkeypatch.setattr(private_runs.subprocess, "run", child)
    result = _run(ref=REF, partition="2026-12-21")

    assert (seen["assets"], seen["ref"], seen["partition"]) == (["orders"], REF, "2026-12-21")
    assert seen["env"]["PHLO_PRIVATE_RUN"] == "true"
    assert seen["env"]["PHLO_AUTO_REFRESH_CONTRACTS"] == "0"
    assert result.assets[0].failed_checks == ("unique",)
    assert result.next_scheduled == datetime(2026, 12, 23, 2, tzinfo=UTC)


def test_a_child_that_dies_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        private_runs.subprocess,
        "run",
        lambda command, **_: subprocess.CompletedProcess(command, 1, "ImportError: no shop\n", ""),
    )
    with pytest.raises(PhloInfrastructureError, match="ImportError: no shop"):
        _run(ref=REF)


def test_only_a_try_ref_is_accepted() -> None:
    with pytest.raises(ValueError, match="not a private copy"):
        _run(ref="main")


def test_the_child_answers_its_request(tmp_path: Path) -> None:
    request, result = tmp_path / "request.json", tmp_path / "result.json"
    request.write_text(json.dumps({"assets": ["orders"]}))
    private_runs.answer_request(lambda asked: {"ran": asked["assets"]}, [str(request), str(result)])
    assert json.loads(result.read_text()) == {"ran": ["orders"]}


def test_only_phlo_makes_a_run_private_and_only_for_assets_that_keep_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    export = AssetSpec(key="export", group=None, description=None)
    model = AssetSpec(
        key="model", group=None, description=None, tags={"phlo/private_run": "supported"}
    )
    assert not verify_private_run(export, "main")
    with pytest.raises(PhloConfigError, match="only through `phlo try run`"):
        verify_private_run(model, REF)
    monkeypatch.setenv("PHLO_PRIVATE_RUN", "true")
    assert verify_private_run(model, REF)
    with pytest.raises(PhloConfigError, match="export cannot run on a private copy"):
        verify_private_run(export, REF)
