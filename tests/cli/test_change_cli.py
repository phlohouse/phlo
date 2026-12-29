"""``phlo change`` writes the files, builds what the change reaches, and says how it went."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from phlo.changes import records
from phlo.changes.records import ChangedFile
from phlo.cli.commands import assets
from phlo.cli.commands import change as command
from phlo.hostjobs import kinds, store
from tests.changes.conftest import (
    AFTER,
    BEFORE,
    MODEL,
    a_change,
    root,  # noqa: F401  # reason: fixture
)

PLAN = {"data": {"assets": ["orders", "daily"], "left_out": ["send_orders"]}}


class _Phlo:
    """Stands in for the other phlo commands that this one runs."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []
        self.answers: dict[str, tuple[int, dict[str, Any]]] = {"try": (0, PLAN)}

    def __call__(self, *arguments: str) -> tuple[int, dict[str, Any]]:
        self.asked.append(arguments)
        return self.answers.get(arguments[0], (0, {}))


@pytest.fixture
def other(monkeypatch: pytest.MonkeyPatch) -> _Phlo:
    found = _Phlo()
    monkeypatch.setattr(command, "_phlo", found)
    monkeypatch.setattr(command, "reload_orchestrator", lambda: None)
    return found


def _change(*arguments: str) -> Result:
    return CliRunner().invoke(command.change_group, list(arguments))


def test_live_builds_what_the_change_reaches_and_undo_builds_it_again(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
) -> None:
    a_change(root)
    result = _change("live", "orders-1", "--yes")
    assert result.exit_code == 0, result.output
    assert (root / MODEL).read_text() == AFTER
    assert other.asked[-1] == ("materialize", "--select", "orders,daily")
    done = records.outcome(root, "orders-1")
    assert done and (done.live.build, done.live.left_out) == ("done", ["send_orders"])

    refused = _change("undo", "orders-1", "--json")
    assert refused.exit_code == 2
    assert (root / MODEL).read_text() == AFTER

    result = _change("undo", "orders-1", "--yes", "--json")
    assert json.loads(result.stdout)["data"]["undone"]["build"] == "done"
    assert (root / MODEL).read_text() == BEFORE
    assert other.asked[-1] == ("materialize", "--select", "orders,daily")


def test_a_project_that_does_not_load_stops_it_before_a_file_is_written(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
) -> None:
    a_change(root)
    other.answers["try"] = (1, {"errors": ["orders reads a table that is not there"]})
    result = _change("live", "orders-1", "--yes")
    assert result.exit_code == 1
    assert "orders reads a table that is not there" in str(result.exception)
    assert (root / MODEL).read_text() == BEFORE
    assert records.outcome(root, "orders-1") is None


def test_a_failed_build_is_said_and_can_be_undone(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
) -> None:
    a_change(root)
    other.answers["materialize"] = (1, {"errors": ["Trino is not there"]})
    result = _change("live", "orders-1", "--yes", "--json")
    answer = json.loads(result.stdout)
    assert (result.exit_code, answer["reason_code"]) == (1, "build_failed")
    assert answer["errors"] == ["Trino is not there"]
    other.answers.pop("materialize")
    assert _change("undo", "orders-1", "--yes").exit_code == 0


def test_it_asks_first_and_names_the_person_on_the_page(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a_change(root)
    assert _change("live", "orders-1").exit_code == 2
    assert _change("live", "orders-1", "--json").exit_code == 2
    assert (root / MODEL).read_text() == BEFORE

    job = store.ask(root, "changes.live", {"change": "orders-1"}, "ben@example.com")
    monkeypatch.setenv("UNDER_PHLO_HOST_JOB", job.id)
    kind, details = kinds.checked("changes.live", {"change": "orders-1"})
    assert _change(*kind.command(details).arguments[1:]).exit_code == 0
    done = records.outcome(root, "orders-1")
    assert done and done.live.by == "ben@example.com"


def test_list_and_show(root: Path) -> None:  # noqa: F811  # reason: fixture
    assert "no changes" in _change("list").stdout
    a_change(root)
    assert "orders-1  being written  Count refunds too" in _change("list").stdout
    shown = _change("show", "orders-1").stdout
    assert "-select 1 as id\n+select 2 as id" in shown


def test_a_table_that_is_turned_off_waits_with_its_build(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (root / "descriptions").mkdir()
    (root / "descriptions/daily.yml").write_text("table: daily\nturned_off: true\n")
    known = [{"asset": "orders", "turned_off": False}, {"asset": "daily", "turned_off": True}]
    monkeypatch.setattr(assets, "known_assets", lambda: known)
    a_change(root)
    result = _change("live", "orders-1", "--yes")
    assert result.exit_code == 0, result.output
    assert "Not built, because turned off: daily" in result.output
    assert other.asked[-1] == ("materialize", "--select", "orders")
    done = records.outcome(root, "orders-1")
    assert done and done.live.left_out == ["send_orders", "daily"]


def test_turning_a_table_off_loads_the_files_again_and_builds_nothing(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded = []
    monkeypatch.setattr(command, "reload_orchestrator", lambda: loaded.append(1))
    path = "descriptions/daily.yml"
    for off, before in (("", None), ("turned_off: true\n", "table: daily\n")):
        a_change(root, ChangedFile(path=path, before=before, content=f"table: daily\n{off}"))
    for change, times in (("orders-1", 0), ("orders-2", 1)):
        result = _change("live", change, "--yes")
        assert result.exit_code == 0, result.output
        assert len(loaded) == times
    assert other.asked == []


def test_one_new_model_is_undone_alone_unless_something_reads_it(
    root: Path,  # noqa: F811  # reason: fixture
    other: _Phlo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = "workflows/transforms/dbt/models/queries"
    change = a_change(
        root,
        ChangedFile(path=f"{folder}/refunds.sql", before=None, content="x\n"),
        ChangedFile(path=f"{folder}/cities.sql", before=None, content="y\n", model="cities"),
    )
    change.model, change.also = "refunds", ["cities"]
    records.write(root, change)
    plan = {"data": {"assets": ["queries.refunds", "queries.cities"], "left_out": []}}
    other.answers["try"] = (0, plan)
    assert _change("live", "orders-1", "--yes").exit_code == 0
    assert other.asked[0] == ("try", "run", "--change", "orders-1", "--dry-run")
    done = records.outcome(root, "orders-1")
    assert done
    assert [step.name for step in done.live.steps] == [
        "Checked the project with the change in it",
        "Wrote 2 files",
        "Loaded the project again",
        "Built 2 tables",
    ]

    known = [{"asset": "report", "reads": ["queries.cities"], "turned_off": False}]
    monkeypatch.setattr(assets, "known_assets", lambda: known)
    refused = _change("undo", "orders-1", "--model", "cities", "--yes")
    assert refused.exit_code == 1
    assert "report is built from it" in str(refused.exception)

    known.clear()
    asked = len(other.asked)
    result = _change("undo", "orders-1", "--model", "cities", "--yes")
    assert result.exit_code == 0, result.output
    assert (root / folder / "refunds.sql").exists()
    assert not (root / folder / "cities.sql").exists()
    assert len(other.asked) == asked  # Nothing is left to build for it.
    assert "Undone alone: cities" in _change("show", "orders-1").stdout
