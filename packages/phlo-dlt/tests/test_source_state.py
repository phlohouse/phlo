"""A DLT cursor moves only with a table write, and survives a new staging folder."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import dlt
import pytest
from phlo.capabilities.write_turn import write_turn
from phlo.logging import get_logger

from phlo_dlt import dlt_helpers
from phlo_dlt.executor import DltIngester
from phlo_dlt.registry import TableConfig
from phlo_dlt.source_state import load_source_state, save_source_state, state_path

PIPELINE = "orders_unpartitioned"
TABLE = "raw.orders"


class Store:
    """A table store that counts merged files and can refuse or lack its table."""

    def __init__(self) -> None:
        self.fail = False
        self.state = "present"

    def observe_table_state(self, *, table_name: str, override_ref: str) -> dict:
        return {"state": self.state, "snapshot_id": "1", "schema_hash": "h", "metadata": {}}


@pytest.fixture
def load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run the ingester over a cursor source; returns (run, store, rows read per run)."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path / "project"))
    staging = {"dir": tmp_path / "container-1"}

    def setup(pipeline_name: str, dataset_name: str):
        root = staging["dir"]
        pipeline = dlt.pipeline(
            pipeline_name=pipeline_name,
            destination=dlt.destinations.filesystem(bucket_url=str(root / "bucket")),
            dataset_name=dataset_name,
            pipelines_dir=str(root),
        )
        return pipeline, root / pipeline_name

    monkeypatch.setattr(dlt_helpers, "setup_dlt_pipeline", setup)
    store = Store()

    def merge(**_kwargs):
        if store.fail:
            raise RuntimeError("write refused")
        store.state = "present"
        return {"rows_inserted": 1, "rows_deleted": 0}

    monkeypatch.setattr("phlo_dlt.executor.merge_to_table_store", merge)
    read: list[list[int]] = []

    cursor = dlt.sources.incremental("at", initial_value=0)

    def source(partition_date: str = ""):
        @dlt.resource(name="orders")
        def orders(at=cursor):
            new = [n for n in (1, 2, 3) if n > at.last_value]
            read.append(new)
            yield [{"id": n, "at": n} for n in new]

        return orders()

    def run(partition: str | None = None, branch: str = "main", **options):
        return DltIngester(
            context=SimpleNamespace(),
            logger=get_logger("source_state"),
            table_config=TableConfig(
                table_name="orders",
                group_name="raw",
                namespace="raw",
                unique_key="id",
                validation_schema=None,
                table_schema=None,
            ),
            table_store_resource=store,
            dlt_source_func=source,
            validate=False,
            add_metadata_columns=False,
            allow_empty=True,
            **options,
        ).run_ingestion(partition, {"branch_name": branch})

    return SimpleNamespace(run=run, store=store, read=read, staging=staging, tmp=tmp_path)


def test_failed_write_does_not_move_the_cursor(load) -> None:
    load.store.fail = True
    with pytest.raises(RuntimeError, match="write refused"):
        load.run()
    assert not state_path(PIPELINE, TABLE).exists()

    load.store.fail = False
    load.run()
    load.run()
    assert load.read == [[1, 2, 3], [1, 2, 3], []]


def test_cursor_survives_a_new_container(load) -> None:
    load.run()
    load.staging["dir"] = load.tmp / "container-2"
    load.run()
    assert load.read == [[1, 2, 3], []]


def test_cursor_is_dropped_when_its_table_is_gone(load) -> None:
    load.run()
    load.store.state = "absent"
    load.run()
    assert load.read == [[1, 2, 3], [1, 2, 3]]


def test_an_unreadable_cursor_goes_with_its_table(load) -> None:
    load.run()
    [state] = (load.tmp / "project" / ".phlo" / "state" / "dlt").rglob("*.json")
    state.write_text("{broken")
    load.store.state = "absent"
    load.run()
    assert load.read == [[1, 2, 3], [1, 2, 3]]


def _report(load, run: str, **state: str) -> None:
    path = load.tmp / "project" / ".phlo" / "wap-reports" / f"{run}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state))


def test_rows_of_a_run_that_was_not_published_are_read_again(load) -> None:
    _report(load, "a", status="promotion_blocked")
    load.run(branch="pipeline-run-a")
    load.run(branch="pipeline-run-a")
    load.run(branch="pipeline-run-b")
    assert load.read == [[1, 2, 3], [], [1, 2, 3]]

    _report(load, "b", status="cleanup_complete", merge_state="merged")
    load.run(branch="pipeline-run-c")
    load.run()
    assert load.read[3:] == [[], []]


def test_a_try_does_not_move_the_cursor(load) -> None:
    load.run(branch="try-orders-20261225000000")
    load.run()
    assert load.read == [[1, 2, 3], [1, 2, 3]]


def test_a_dropped_table_forgets_a_published_run_but_not_one_that_waits(load) -> None:
    _report(load, "a", status="promoted")
    _report(load, "b", status="promotion_pending")
    load.run(branch="pipeline-run-a")
    load.run(branch="pipeline-run-b")
    load.store.state = "absent"
    load.run("2026-01-01")
    _report(load, "b", status="promoted")
    load.run()
    assert load.read == [[1, 2, 3], [], [1, 2, 3], []]


def test_first_partition_after_a_lost_table_resets_every_partition(load) -> None:
    days = ("2026-01-01", "2026-01-02")
    for day in days:
        load.run(day)
    load.store.state = "absent"
    # The first day creates the table again, so the second one finds it present.
    for day in days:
        load.run(day)
    assert load.read == [[1, 2, 3]] * 4


def test_source_without_state_leaves_no_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    save_source_state("plain", TABLE, {"plain": {}})
    assert not state_path("plain", TABLE).exists()
    assert load_source_state("plain", TABLE) == {}


def test_unreadable_state_stops_the_run(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    path = state_path("orders", TABLE)
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not readable JSON"):
        load_source_state("orders", TABLE)


def test_a_load_reads_its_source_and_then_waits_for_its_turn_to_write(load, monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        "phlo_dlt.executor.merge_to_table_store",
        lambda **_kwargs: seen.append("write") or {"rows_inserted": 1, "rows_deleted": 0},
    )

    def turn() -> None:
        assert load.read
        seen.append("turn")

    with write_turn(turn):
        load.run()
    assert seen == ["turn", "write"]


def test_a_load_whose_table_is_not_there_yet_waits_before_it_reads(load) -> None:
    """The day before may make the table, whose columns and source state count for this one."""
    load.store.state = "absent"
    turns: list[int] = []
    with write_turn(lambda: turns.append(len(load.read))):
        load.run()
    assert turns[0] == 0


def test_an_empty_load_that_replaces_a_table_waits_to_see_its_columns(load, monkeypatch) -> None:
    load.run()
    seen: list[str] = []

    def with_no_rows(staged, *_args):
        seen.append("columns")
        return staged

    monkeypatch.setattr("phlo_dlt.executor.with_no_rows", with_no_rows)
    with write_turn(lambda: seen.append("turn")):
        load.run(merge_strategy="replace")
    assert load.read[-1] == []
    assert seen == ["turn", "columns"]
