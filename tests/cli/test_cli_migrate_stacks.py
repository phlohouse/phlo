"""``phlo migrate stacks``: what moving to each stack would mean, for the Move page."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from click.testing import CliRunner

from phlo.cli.commands import stack_overview
from phlo.cli.main import cli
from phlo.operations.stack_move import MoveRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("installed_once")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "shop"\ndependencies = ["phlo[puddle]"]\n'
    )
    (tmp_path / "phlo.yaml").write_text("name: shop\nenv:\n  PHLO_ORCHESTRATOR: dbos\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(stack_overview, "require_uv_project", lambda _root: "uv")
    monkeypatch.setattr(stack_overview, "_containers_run", lambda: False)
    return tmp_path


def _moved(root: Path, move_id: str, **fields: Any) -> None:
    folder = root / ".phlo" / "state" / "stack-moves" / move_id
    folder.mkdir(parents=True)
    record = MoveRecord(move_id, "puddle", "lake", "a", "b", **fields)
    (folder / "move.json").write_text(json.dumps(record.to_dict()))


def _overview() -> dict[str, Any]:
    result = CliRunner().invoke(cli, ["migrate", "stacks", "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_each_stack_says_what_it_is_and_what_moving_there_takes(project: Path) -> None:
    (project / "model.sql").write_text("select strftime(at, '%Y') from t")
    found = _overview()
    assert (found["stack"], found["not_possible"], found["moves"]) == ("puddle", None, [])
    stacks = {stack["name"]: stack for stack in found["stacks"]}
    assert list(stacks) == ["puddle", "pond", "lake"]
    assert stacks["pond"]["files"] == "SeaweedFS"
    # Both read SQL with DuckDB.
    assert stacks["pond"]["problems"] == []
    assert "model.sql" in stacks["lake"]["problems"][0]
    assert stacks["lake"]["containers_run"] is False
    assert not stacks["lake"]["has_old_tables"]


def test_a_bucket_of_ones_own_stays_on_every_stack(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\nobject_store:\n  url: s3://acme/lake\n")
    assert {stack["files"] for stack in _overview()["stacks"]} == {"Your own bucket"}


def test_a_project_that_nobody_can_place_says_why(project: Path) -> None:
    (project / "pyproject.toml").write_text('[project]\nname = "shop"\ndependencies = []\n')
    found = _overview()
    assert found["stack"] is None
    assert "Cannot tell which stack" in found["not_possible"]
    assert len(found["stacks"]) == 3


def test_past_moves_are_newest_first_and_only_the_last_can_be_undone(project: Path) -> None:
    pyproject = project / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("puddle", "lake"))
    done = {"tables": [{"target_rows": 3}, {"target_rows": 4}], "views": [{"name": "v"}]}
    _moved(project, "20261201T100000000000Z", status="completed")
    _moved(project, "20261202T100000000000Z", status="failed", error="no space left")
    _moved(project, "20261203T100000000000Z", status="completed", result=done)
    found = _overview()
    last, failed, first = found["moves"]
    assert last["started_at"] == "2026-12-03T10:00:00+00:00"
    assert (last["tables"], last["rows"], last["views_not_made"]) == (2, 7, [])
    assert [move["can_undo"] for move in found["moves"]] == [True, False, False]
    assert (failed["error"], first["error"]) == ("no space left", None)
    puddle = found["stacks"][0]
    assert puddle["has_old_tables"]


def test_a_move_that_failed_leaves_the_one_before_it_to_undo(project: Path) -> None:
    _moved(project, "20261201T100000000000Z", status="completed")
    _moved(project, "20261202T100000000000Z", status="failed", error="no space left")
    assert [move["can_undo"] for move in _overview()["moves"]] == [False, True]


def test_a_folder_that_is_no_project_says_so(project: Path) -> None:
    (project / "phlo.yaml").unlink()
    found = _overview()
    assert found["stack"] is None
    assert "is not a phlo project" in found["not_possible"]


def test_the_terminal_gets_sentences(project: Path) -> None:
    result = CliRunner().invoke(cli, ["migrate", "stacks"])
    assert "This project is on the puddle stack." in result.output
    assert "puddle (here): One person on one machine" in result.output
