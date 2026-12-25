"""``@phlo.observe(row_count_change=...)`` compares each load with the one before."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import phlo
from phlo.capabilities import (
    AssetSpec,
    QueryEngineSpec,
    QueryRows,
    clear_all_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.hooks import QualityResultEvent, get_hook_bus
from phlo.row_counts import check_limits, row_count_check


class Engine:
    """Counts what the test says is in each ref's table."""

    def __init__(self, tables: dict[str, int], ref: str = "main") -> None:
        self.tables, self.ref = tables, ref

    def query(self, sql: str) -> QueryRows:
        if "information_schema" in sql:
            return QueryRows(["n"], ["bigint"], [(int(self.ref in self.tables),)])
        assert sql == 'SELECT COUNT(*) FROM "raw"."orders"'
        return QueryRows(["n"], ["bigint"], [(self.tables[self.ref],)])

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"


class RefEngine(Engine):
    def for_ref(self, ref: str) -> RefEngine:
        return RefEngine(self.tables, ref)


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_all_capabilities()
    phlo.clear_flow_declarations()
    yield tmp_path
    clear_all_capabilities()
    phlo.clear_flow_declarations()


def runtime(run_id: str = "run", **tags: str) -> Any:
    return SimpleNamespace(run_id=run_id, partition_key=None, tags=tags, resources={})


def load(rows: int, limits: dict[str, float], **tags: str):
    """Load ``raw.orders`` so that it has this many rows, and check it."""
    tables = {"main": rows}
    register_capability("query_engine", QueryEngineSpec(name="test", provider=Engine(tables)))
    check = row_count_check("raw.orders", limits)
    assert check.fn is not None
    return check.fn(runtime(**tags))


def test_a_change_within_the_limits_passes_and_a_larger_one_warns_or_fails() -> None:
    limits = {"warn": 0.3, "fail": 0.6}
    first = load(100, limits)
    assert first.passed
    assert "note" in first.metadata

    assert load(130, limits).passed
    grown = load(182, limits)
    assert (grown.passed, grown.severity) == (False, "warn")
    assert grown.metadata["row_count_before"] == 130
    shrunk = load(50, limits)
    assert (shrunk.passed, shrunk.severity) == (False, "error")
    assert shrunk.metadata["failure_message"] == (
        "raw.orders went from 182 to 50 rows. That is a change of 72.5%, and the limit is 60%."
    )


def test_a_failed_load_is_not_what_the_next_one_is_compared_with() -> None:
    load(100, {"fail": 0.5})
    assert not load(10, {"fail": 0.5}).passed
    again = load(10, {"fail": 0.5})
    assert not again.passed
    assert again.metadata["row_count_before"] == 100
    assert load(90, {"fail": 0.5}).passed


def test_a_table_that_loses_every_row_fails_and_filling_an_empty_one_passes() -> None:
    load(100, {"warn": 0.5})
    assert not load(0, {"warn": 0.5}).passed
    assert load(100, {"warn": 0.5}).passed


def test_each_environment_has_its_own_count() -> None:
    load(100, {"warn": 0.1})
    assert load(5, {"warn": 0.1}, ref="dev").passed
    assert load(100, {"warn": 0.1}).passed


def test_a_staged_table_is_compared_with_the_live_one_and_not_noted(project: Path) -> None:
    tables = {"main": 100, "pipeline-run-1": 20}
    register_capability("query_engine", QueryEngineSpec(name="test", provider=RefEngine(tables)))
    check = row_count_check("raw.orders", {"fail": 0.5}).fn
    assert check is not None

    staged = check(runtime(**{"phlo/wap_branch": "pipeline-run-1"}))
    assert not staged.passed
    assert staged.metadata["row_count_before"] == 100
    assert not (project / ".phlo" / "state" / "row-counts").exists()

    del tables["main"]
    assert check(runtime(**{"phlo/wap_branch": "pipeline-run-1"})).passed


def test_a_try_does_not_change_what_the_next_load_is_compared_with() -> None:
    load(100, {"warn": 0.5})
    assert not load(10, {"warn": 0.5}, ref="try-orders-20261225120000").passed
    assert load(100, {"warn": 0.5}).metadata["row_count_before"] == 100


def test_observe_puts_the_check_on_the_asset_that_writes_the_table() -> None:
    register_capability(
        "asset",
        AssetSpec(
            key="load_orders",
            group="shop",
            description=None,
            metadata={"phlo/relation": "raw.orders"},
        ),
    )
    register_capability(
        "asset",
        AssetSpec(
            key="orders", group="shop", description=None, metadata={"phlo/relation": "gold.orders"}
        ),
    )

    @phlo.observe(table="raw.orders", row_count_change={"warn": 0.3})
    def raw_orders() -> None: ...

    @phlo.observe(table="gold.orders", row_count_change={"fail": 0.3})
    def gold_orders() -> None: ...

    checks = {
        check.asset_key: check
        for check in get_capability_registry().list("check")
        if check.name == "row_count_change"
    }
    assert set(checks) == {"load_orders", "orders"}
    assert checks["load_orders"].fn is not None
    assert not checks["load_orders"].blocking
    assert checks["orders"].blocking


def test_the_result_is_sent_to_whoever_listens(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(get_hook_bus(), "emit", sent.append)
    load(100, {"warn": 0.1})
    load(200, {"warn": 0.1})

    results = [event for event in sent if isinstance(event, QualityResultEvent)]
    assert [(event.check_name, event.passed, event.severity) for event in results] == [
        ("row_count_change", True, None),
        ("row_count_change", False, "warn"),
    ]


@pytest.mark.parametrize(
    "limits",
    [
        {},
        {"warning": 0.3},
        {"warn": "a lot"},
        {"warn": -1},
        {"warn": True},
        {"warn": 0.6, "fail": 0.3},
    ],
)
def test_limits_that_make_no_sense_are_refused(limits: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="row_count_change"):
        check_limits(limits)
