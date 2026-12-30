"""CLI tests for ``phlo try`` on the fake lakehouse, engine and orchestrator of tests/tries."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import PartitionSpec
from phlo.cli.commands.try_model import try_group
from tests.tries.conftest import (  # noqa: F401  # reason: fixtures
    LIVE,
    Lake,
    Orchestrator,
    lake,
    model,
    orchestrator,
    project,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

ORDERS = (
    "SELECT * FROM (VALUES (1, 'GB', 10.5::DOUBLE), (2, 'DE', 7::DOUBLE)) t(id, country, amount)"
)


@pytest.fixture(autouse=True)
def _project(
    project: Path,  # noqa: F811  # reason: fixture
    lake: Lake,  # noqa: F811  # reason: fixture
    orchestrator: Orchestrator,  # noqa: F811  # reason: fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    registry = get_capability_registry()
    registry.clear("asset")
    registry.register("asset", model("orders", unique_key=["id"]))
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(orchestrator, "load_user_pipelines", lambda: None, raising=False)
    lake.build(LIVE, "orders", ORDERS)
    orchestrator.builds["orders"] = ORDERS.replace("10.5", "12.25")
    yield
    registry.clear("asset")


def _phlo(*args: str) -> Result:
    return CliRunner().invoke(try_group, [*args])


def test_run_says_what_changed_and_how_to_look_again() -> None:
    daily = replace(model("orders", unique_key=["id"]), partitions=PartitionSpec(kind="daily"))
    get_capability_registry().register("asset", daily)
    result = _phlo("run", "orders", "--partition", "2026-12-21", "--local")
    assert result.exit_code == 0, result.output
    assert "Trying orders, for 2026-12-21" in result.stderr
    assert "Live tables are not changed by this run." in result.stderr
    assert "raw.orders             2            2       0         0         1" in result.stdout
    assert "raw.orders, matched on id" in result.stdout
    assert "1   10.5  ->  12.25" in result.stdout
    assert "Run: phlo try inspect orders-1" in result.stdout


def test_json_is_one_document_and_a_failure_exits_1(orchestrator: Orchestrator) -> None:  # noqa: F811  # reason: fixture
    from phlo.capabilities.interfaces import PrivateRunAsset

    result = _phlo("run", "orders", "--local", "--json")
    payload = json.loads(result.stdout)
    assert (result.exit_code, payload["status"]) == (0, "success")
    assert payload["data"]["try"]["comparisons"][0]["changed_columns"] == {"amount": 1}
    assert payload["data"]["samples"]["raw.orders"]["changed"][0]["key"] == {"id": 1}

    orchestrator.builds["orders"] = lambda _: PrivateRunAsset("orders", "failed", error="bad SQL")
    result = _phlo("run", "orders", "--local", "--json")
    payload = json.loads(result.stdout)
    assert (result.exit_code, payload["status"], payload["reason_code"]) == (
        1,
        "error",
        "try_failed",
    )
    assert payload["errors"] == ["bad SQL"]

    seen = _phlo("inspect", payload["data"]["try"]["name"], "--local", "--json")
    assert (seen.exit_code, json.loads(seen.stdout)["status"]) == (1, "error")


def test_list_inspect_and_discard(lake: Lake) -> None:  # noqa: F811  # reason: fixture
    assert "There are no tries" in _phlo("list").output
    _phlo("run", "orders", "--local")

    assert "orders-1" in _phlo("list").output
    detail = _phlo("inspect", "orders-1", "--table", "orders", "--local")
    assert "10.5  ->  12.25" in detail.output
    unknown = _phlo("inspect", "orders-1", "--table", "nope", "--local")
    assert unknown.exit_code == 1 and "Compared tables: raw.orders" in unknown.output

    refused = _phlo("discard", "orders-1", "--local", "--non-interactive")
    assert refused.exit_code == 2 and lake.refs
    for wrong in ((), ("orders-1", "--all")):
        assert "or --all" in _phlo("discard", *wrong, "--local", "--yes").output
    everything = _phlo("discard", "--all", "--local", "--yes")
    assert everything.output == "Discarded orders-1.\n"
    assert _phlo("discard", "--all", "--local", "--yes").output == "There are no tries.\n"
    assert (lake.refs, "There are no tries" in _phlo("list").output) == ([], True)


def test_without_local_the_command_runs_in_the_orchestrators_container(
    monkeypatch: pytest.MonkeyPatch,
    lake: Lake,  # noqa: F811  # reason: fixture
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        "phlo.cli.commands.exports.run_in_orchestrator", lambda child: calls.append(child) or 0
    )
    _phlo("run", "orders", "--partition", "2026-12-21", "--key", "id", "--json")
    _phlo("discard", "orders-1", "--yes")
    run = "phlo try run orders --partition 2026-12-21 --key id --local --json"
    assert [" ".join(call) for call in calls] == [run, "phlo try discard orders-1 --yes --local"]
    assert lake.refs == []
