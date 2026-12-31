"""``@phlo.observe(row_count_change=...)`` compares each load with the one before."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import phlo
from phlo.capabilities import (
    AssetSpec,
    QueryEngineSpec,
    QueryRows,
    RunSpec,
    clear_all_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.exceptions import PhloConfigError
from phlo.hooks import QualityResultEvent, get_hook_bus
from phlo.row_counts import (
    check_limits,
    forget_counts,
    publish_counts,
    row_count_check,
    validate_watched_tables,
)


class Engine:
    """Counts what the test says is in each ref's table."""

    def __init__(self, tables: dict[str, int], ref: str = "main") -> None:
        self.tables, self.ref = tables, ref

    def query(self, sql: str) -> QueryRows:
        if "information_schema" in sql:
            there = [("BASE TABLE",)] if self.ref in self.tables else []
            return QueryRows(["table_type"], ["varchar"], there)
        source = sql.removeprefix("SELECT COUNT(*) FROM ")
        ref = self.ref
        if source.startswith('"copy_'):
            ref, source = source.removeprefix('"copy_').split('".', 1)
        assert source.removeprefix('"iceberg".') == '"raw"."orders"'
        return QueryRows(["n"], ["bigint"], [(self.tables[ref],)])

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"


class CopyEngine(Engine):
    """Reads each private copy under a catalogue of its own, as Trino and DuckDB do."""

    def provision_ref_query_catalog(self, ref: str) -> str:
        return f"copy_{ref}"

    def drop_ref_query_catalog(self, ref: str) -> None: ...


def use(engine: Engine) -> None:
    register_capability("query_engine", QueryEngineSpec(name="test", provider=engine))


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
    use(Engine(tables))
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


def on_a_copy(ref: str, table: str = "raw.orders"):
    check = row_count_check(table, {"fail": 0.5}).fn
    assert check is not None
    return check(runtime(ref=ref))


def test_a_staged_table_is_compared_with_the_live_one() -> None:
    tables = {"main": 100, "pipeline-run-1": 20}
    use(CopyEngine(tables))

    staged = on_a_copy("pipeline-run-1")
    assert not staged.passed
    assert staged.metadata["row_count_before"] == 100
    assert not on_a_copy("pipeline-run-1", "iceberg.raw.orders").passed

    del tables["main"]
    assert on_a_copy("pipeline-run-1").passed


def test_a_published_load_is_what_the_next_one_is_compared_with() -> None:
    load(100, {"fail": 0.3})
    use(CopyEngine({"main": 100, "pipeline-run-1": 120, "pipeline-run-2": 140}))
    assert on_a_copy("pipeline-run-1").passed
    assert on_a_copy("pipeline-run-2").passed

    forget_counts("pipeline-run-2")
    publish_counts("pipeline-run-2", "main")
    assert load(125, {"fail": 0.3}).metadata["row_count_before"] == 100

    publish_counts("pipeline-run-1", "main")
    assert load(135, {"fail": 0.3}).metadata["row_count_before"] == 120


def test_only_the_counts_of_a_staged_run_can_be_forgotten() -> None:
    with pytest.raises(ValueError, match="main"):
        forget_counts("main")


def test_a_try_does_not_change_what_the_next_load_is_compared_with(project: Path) -> None:
    load(100, {"warn": 0.5})
    use(CopyEngine({"main": 100, "try-orders-20261225120000": 10}))
    assert not on_a_copy("try-orders-20261225120000").passed
    assert load(100, {"warn": 0.5}).metadata["row_count_before"] == 100
    folders = (project / ".phlo" / "state" / "row-counts").iterdir()
    assert [folder.name for folder in folders] == ["main"]


def test_an_engine_that_cannot_read_a_copy_says_so_and_does_not_count_the_live_table() -> None:
    use(Engine({"main": 100}))
    with pytest.raises(PhloConfigError, match="cannot read the private copy"):
        on_a_copy("pipeline-run-1")


@pytest.mark.parametrize("writers", [0, 1, 2])
def test_a_table_needs_one_asset_that_writes_it(
    writers: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr("phlo.row_counts.logger.warning", lambda text, **_: said.append(text))
    for number in range(writers):
        metadata = {"phlo/relation": "raw.orders"}
        spec = AssetSpec(key=f"load_{number}", group="shop", description=None, metadata=metadata)
        register_capability("asset", spec)

    @phlo.observe(table="raw.orders", row_count_change={"warn": 0.3})
    def raw_orders() -> None: ...

    registry = get_capability_registry()
    keys = {asset.key for asset in registry.list("asset")}
    refused = pytest.raises(PhloConfigError, match="load_0, load_1") if writers == 2 else None
    with refused or nullcontext():
        validate_watched_tables(registry.list("check"), keys)
    assert bool(said) == (writers == 0)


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


def test_a_table_can_be_watched_by_the_name_of_its_asset() -> None:
    register_capability(
        "asset",
        AssetSpec(
            key="dlt_orders",
            group=None,
            description=None,
            metadata={"phlo/relation": "raw.orders"},
            run=RunSpec(fn=lambda _: []),
        ),
    )

    @phlo.observe(table="dlt_orders", freshness_hours=4, row_count_change={"warn": 0.3})
    def orders() -> None: ...

    use(Engine({"main": 100}))
    (check,) = get_capability_registry().list("check")
    (asset,) = get_capability_registry().list("asset")

    assert check.asset_key == "dlt_orders"
    assert check.fn(runtime()).metadata["row_count"] == 100
    assert asset.run.freshness_hours is not None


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
