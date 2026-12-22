"""``phlo migrate stack``: what it refuses, asks and reports."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.cli.commands import migrate_stack
from phlo.cli.main import cli
from phlo.operations.stack_move import MoveRecord, StackMoveError, moves

PYPROJECT = '[project]\nname = "shop"\ndependencies = ["phlo[{extras}]"]\n'


class FakeMove:
    """Stands in for the move itself; its steps are tested on their own."""

    exec_service = "runner"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def move(self, record: MoveRecord, edit: Any, **options: Any) -> None:
        self.calls.append((f"{record.source} to {record.target}", options))
        record.status = "completed"
        record.result = {
            "tables": [{"target_rows": 3}, {"target_rows": 4}],
            "history": {"loads": 5},
            "views": [{"name": "ok", "error": None}, {"name": "broken", "error": "no column"}],
        }

    def undo(self, record: MoveRecord) -> None:
        self.calls.append((f"undo {record.id}", {}))

    def has_containers(self, _service: str) -> bool:
        return False


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT.format(extras="ducklake"))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeMove:
    move = FakeMove()
    monkeypatch.setattr(migrate_stack, "_mover", lambda *_args, **_options: (move, move))
    monkeypatch.setattr(migrate_stack, "require_uv_project", lambda _root: "uv")
    monkeypatch.setattr(migrate_stack, "_exec_service", lambda: move.exec_service)
    return move


def _run(*args: str, answer: str | None = None) -> Any:
    return CliRunner().invoke(cli, ["migrate", "stack", *args], input=answer)


def _finished(root: Path, move_id: str, **fields: Any) -> None:
    folder = root / ".phlo" / "state" / "stack-moves" / move_id
    folder.mkdir(parents=True)
    record = MoveRecord(move_id, "ducklake", "lakehouse", "a", "b", **fields)
    (folder / "move.json").write_text(json.dumps(record.to_dict()))


def test_a_move_asks_first_and_reports_what_it_did(project: Path, fake: FakeMove) -> None:
    assert _run("lakehouse", answer="n\n").exit_code == 130
    assert fake.calls == []
    result = _run("lakehouse", answer="y\n")
    assert result.exit_code == 0, result.output
    assert fake.calls == [("ducklake to lakehouse", {"replace": False, "local": True})]
    assert "read back: 2, with 7 rows" in result.output
    assert "marked as done: 5" in result.output
    assert "Views created: ok" in result.output
    assert "View broken was not created: no column" in result.output


def test_json_output_is_only_json(project: Path, fake: FakeMove) -> None:
    result = _run("lakehouse", "--yes", "--json")
    assert json.loads(result.stdout)["data"]["status"] == "completed"


def test_sql_problems_stop_a_move_unless_told_otherwise(project: Path, fake: FakeMove) -> None:
    (project / "model.sql").write_text("select strftime(at, '%Y') from t")
    checked = _run("lakehouse", "--check")
    assert checked.exit_code == 1
    assert "model.sql" in checked.output
    refused = _run("lakehouse", "--yes")
    assert refused.exit_code == 1
    assert "--ignore-sql" in refused.output
    assert fake.calls == []
    assert _run("lakehouse", "--yes", "--ignore-sql").exit_code == 0


def test_sql_to_look_at_does_not_stop_a_move(project: Path, fake: FakeMove) -> None:
    (project / "model.sql").write_text("select a || b from t")
    checked = _run("lakehouse", "--check")
    assert checked.exit_code == 0
    assert "SQL to look at" in checked.output
    assert fake.calls == []
    assert _run("lakehouse", "--yes").exit_code == 0


@pytest.mark.parametrize(
    ("args", "extras", "message"),
    [
        (["ducklake"], "ducklake", "already on the ducklake stack"),
        (["nowhere"], "ducklake", "No stack named 'nowhere'"),
        (["lakehouse"], "ducklake,defaults", "Cannot tell which stack"),
        (["lakehouse", "--undo"], "ducklake", "Name the stack to move to, or pass --undo"),
        ([], "ducklake", "Name the stack to move to, or pass --undo"),
        (["--undo", "--yes"], "ducklake", "There is no move to undo"),
    ],
)
def test_what_cannot_be_moved_is_said_plainly(
    project: Path, fake: FakeMove, args: list[str], extras: str, message: str
) -> None:
    (project / "pyproject.toml").write_text(PYPROJECT.format(extras=extras))
    result = _run(*args)
    assert result.exit_code != 0
    assert message in result.output
    assert fake.calls == []


def test_moving_back_replaces_the_old_tables_only_when_told_to(
    project: Path, fake: FakeMove
) -> None:
    _finished(project, "1", status="completed")
    (project / "pyproject.toml").write_text(PYPROJECT.format(extras="defaults"))
    refused = _run("ducklake", "--yes")
    assert refused.exit_code == 1
    assert "--replace" in refused.output
    assert _run("ducklake", "--yes", "--replace").exit_code == 0
    assert fake.calls == [("lakehouse to ducklake", {"replace": True, "local": True})]


def test_undo_takes_the_last_completed_move(project: Path, fake: FakeMove) -> None:
    _finished(project, "1", status="completed")
    _finished(project, "2", status="failed")
    assert _run("--undo", "--yes").exit_code == 0
    assert fake.calls == [("undo 1", {})]
    assert [move.status for move in moves(project)] == ["completed", "failed"]
    _finished(project, "3", status="undone")
    assert "There is no move to undo" in _run("--undo", "--yes").output


def test_a_failed_move_exits_with_its_advice(
    project: Path, fake: FakeMove, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: Any, **_options: Any) -> None:
        raise StackMoveError("it broke", ["try this"])

    monkeypatch.setattr(fake, "move", fail)
    result = _run("lakehouse", "--yes")
    assert result.exit_code == 1
    assert "it broke\ntry this" in result.output


@pytest.mark.parametrize("option", ["--check", "--yes"])
def test_a_project_without_an_orchestrator_service_is_refused_unchanged(
    project: Path, monkeypatch: pytest.MonkeyPatch, option: str
) -> None:
    adapter = SimpleNamespace(
        metadata=SimpleNamespace(name="local"), exec_service_name=lambda: None
    )
    monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", lambda: adapter)
    before = (project / "pyproject.toml").read_text()
    result = _run("lakehouse", option)
    assert result.exit_code != 0
    assert "local runs this project's assets on this machine" in result.output
    assert (project / "pyproject.toml").read_text() == before
    assert moves(project) == []
