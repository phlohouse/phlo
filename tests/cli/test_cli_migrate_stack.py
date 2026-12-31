"""``phlo migrate stack``: what it refuses, asks and reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from phlo import wap_offer
from phlo.cli.commands import migrate_stack
from phlo.cli.main import cli
from phlo.cli.templates.stacks import STACKS
from phlo.operations.stack_move import MoveRecord, StackMoveError, moves

pytestmark = pytest.mark.usefixtures("installed_once")

PYPROJECT = '[project]\nname = "shop"\ndependencies = ["phlo[{extras}]"]\n'


class FakeMove:
    """Stands in for the move itself; its steps are tested on their own."""

    exec_service: str | None = "runner"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def move(self, record: MoveRecord, edit: Any, **options: Any) -> None:
        self.calls.append((f"{record.source} to {record.target}", options))
        record.status = "completed"
        record.result = {
            "tables": [{"target_rows": 3}, {"target_rows": 4}],
            "history": {"loads": 9, "new_loads": 5},
            "views": [{"name": "ok", "error": None}, {"name": "broken", "error": "no column"}],
        }

    def undo(self, record: MoveRecord) -> None:
        self.calls.append((f"undo {record.id}", {}))

    def has_containers(self, _service: str) -> bool:
        return False


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT.format(extras="puddle"))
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
    record = MoveRecord(move_id, "puddle", "lake", "a", "b", **fields)
    (folder / "move.json").write_text(json.dumps(record.to_dict()))


@pytest.mark.parametrize("where", ["phlo.yaml", ".phlo/transformation-provider"])
def test_a_project_switched_to_dbt_takes_it_along(project: Path, where: str) -> None:
    (project / "pyproject.toml").write_text(PYPROJECT.format(extras="lake,dagster,transform"))
    if where == "phlo.yaml":
        (project / where).write_text("name: shop\nenv:\n  PHLO_TRANSFORMATION_PROVIDER: dbt\n")
    else:
        (project / ".phlo").mkdir(exist_ok=True)
        (project / where).write_text("dbt\n")
    edit = migrate_stack.stack_edit(project, STACKS["lake"], STACKS["pond"])
    assert "phlo[pond,dagster,transform,dbt]" in edit.pyproject


def test_a_move_asks_first_and_reports_what_it_did(
    project: Path, fake: FakeMove, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.cli.output.is_interactive", lambda: True)
    assert _run("lake", answer="n\n").exit_code == 130
    assert fake.calls == []
    result = _run("lake", answer="y\n")
    assert result.exit_code == 0, result.output
    assert fake.calls == [("puddle to lake", {"replace": False, "local": True})]
    assert "2 tables with 7 rows, copied and checked" in result.output
    assert "5 marked as done" in result.output
    assert "  Views    ok" in result.output
    assert "View broken was not created: no column" in result.output


@pytest.mark.parametrize("args", [["lake"], ["--undo"], ["lake", "--json"], ["--undo", "--json"]])
def test_a_script_is_never_asked(project: Path, fake: FakeMove, args: list[str]) -> None:
    if "--undo" in args:
        _finished(project, "1", status="completed")
    result = _run(*args)
    assert result.exit_code == 2, result.output
    assert "--yes" in result.output
    assert fake.calls == []
    if "--json" in args:
        assert result.stdout == ""


def test_json_output_is_only_json(project: Path, fake: FakeMove) -> None:
    result = _run("lake", "--yes", "--json")
    assert json.loads(result.stdout)["data"]["status"] == "completed"


def test_sql_problems_stop_a_move_unless_told_otherwise(project: Path, fake: FakeMove) -> None:
    (project / "model.sql").write_text("select strftime(at, '%Y') from t")
    checked = _run("lake", "--check")
    assert checked.exit_code == 1
    assert "model.sql" in checked.output
    refused = _run("lake", "--yes")
    assert refused.exit_code == 1
    assert "--ignore-sql" in refused.output
    assert fake.calls == []
    assert _run("lake", "--yes", "--ignore-sql").exit_code == 0


def test_sql_to_look_at_does_not_stop_a_move(project: Path, fake: FakeMove) -> None:
    (project / "model.sql").write_text("select a || b from t")
    checked = _run("lake", "--check")
    assert checked.exit_code == 0
    assert "SQL to look at" in checked.output
    assert fake.calls == []
    assert _run("lake", "--yes").exit_code == 0


@pytest.mark.parametrize(
    ("args", "extras", "message"),
    [
        (["puddle"], "puddle", "already on the puddle stack"),
        (["nowhere"], "puddle", "No stack named 'nowhere'"),
        (["lake"], "puddle,defaults", "Cannot tell which stack"),
        (["lake", "--undo"], "puddle", "Name the stack to move to, or pass --undo"),
        ([], "puddle", "Name the stack to move to, or pass --undo"),
        (["--undo", "--yes"], "puddle", "There is no move to undo"),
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


@pytest.mark.parametrize("split", [False, True])
def test_write_audit_publish_stops_a_move_to_a_stack_without_branches(
    project: Path, fake: FakeMove, monkeypatch: pytest.MonkeyPatch, split: bool
) -> None:
    (project / "pyproject.toml").write_text(PYPROJECT.format(extras="lake"))
    wap = "wap:\n  enabled: true\n"
    (project / "phlo.yaml").write_text("name: shop\n" + ("include: [wap.yaml]\n" if split else wap))
    if split:
        (project / "wap.yaml").write_text(wap)
    result = _run("puddle", "--yes")
    assert result.exit_code != 0
    assert "write-audit-publish" in result.output
    assert "phlo settings set wap.enabled=false" in result.output
    assert fake.calls == []
    # What the installed catalogue declares decides, as it does for a new project.
    monkeypatch.setattr(wap_offer, "catalog_branches", lambda _name: True)
    result = _run("puddle", "--yes")
    assert result.exit_code == 0, result.output


def test_moving_back_replaces_the_old_tables_only_when_told_to(
    project: Path, fake: FakeMove
) -> None:
    _finished(project, "1", status="completed")
    (project / "pyproject.toml").write_text(PYPROJECT.format(extras="defaults"))
    refused = _run("puddle", "--yes")
    assert refused.exit_code == 1
    assert "--replace" in refused.output
    assert _run("puddle", "--yes", "--replace").exit_code == 0
    assert fake.calls == [("lake to puddle", {"replace": True, "local": True})]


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
    result = _run("lake", "--yes")
    assert result.exit_code == 1
    assert "✗ it broke\n  try this" in result.output


@pytest.mark.parametrize("target", ["pond", "lake"])
def test_a_project_that_runs_on_this_machine_moves_too(
    project: Path, fake: FakeMove, target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.cli.output.is_interactive", lambda: True)
    fake.exec_service = None
    result = _run(target, answer="y\n")
    assert result.exit_code == 0, result.output
    assert "`phlo worker`" in result.output
    assert fake.calls == [(f"puddle to {target}", {"replace": False, "local": False})]
