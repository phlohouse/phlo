"""A move between stacks: its order, what a failure leaves, and going back."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from phlo.config.project_file import FileChange
from phlo.operations.generated_stack import BASELINE, generation_baseline
from phlo.operations.run_history import history_dir
from phlo.operations.stack_move import (
    MoveRecord,
    ProjectCommands,
    StackEdit,
    StackMove,
    StackMoveError,
    move_folder,
    moves,
    new_record,
)
from phlo.plugins.compose.native import note_stopped, stopped_processes
from phlo.upgrade.engine import CommandResult

EDIT = StackEdit(settings=[FileChange("phlo.yaml", "old", "new")], pyproject="new packages")
START = "services start --ready-timeout 300"
OLD_FILES = {"phlo.yaml": "old", "pyproject.toml": "old packages", "uv.lock": "old lock"}


class RecordedCommands:
    """Records each step with the packages that are installed when it runs."""

    def __init__(
        self, root: Path, *, up: bool = False, fail_at: str | None = None, times: int = 1
    ) -> None:
        self.root = root
        self.up = up
        self.fail_at = fail_at
        self.times = times
        self.steps: list[str] = []
        self.tables: list[dict[str, Any]] = [_table("raw.orders")]
        self.loads: list[dict[str, Any]] = []
        self.ran = True
        self.load_at_start = False
        self.on_init: Callable[[], Any] = lambda: None
        # The container the assets run in on the new stack.
        self.service: str | None = "runner"
        # Whether the new stack's services are processes on this machine.
        self.processes = False
        self.services = ["postgres"]
        self.turned_on: set[str] = set()

    def _step(self, step: str) -> None:
        packages = (self.root / "pyproject.toml").read_text()
        self.steps.append(f"{step} [{packages}]")
        if step == self.fail_at and self.times:
            self.times -= 1
            raise StackMoveError(f"{step} broke")

    def without_containers(self) -> bool:
        return self.processes

    def phlo(self, *args: str) -> str:
        if args[:2] in {("migrate", "stack-export"), ("migrate", "stack-import")}:
            self._part(args, "here")
            return ""
        self._step(" ".join(args))
        if args[:2] == ("services", "start"):
            self.up = True
            if self.load_at_start:
                now = datetime.now(UTC).isoformat()
                self.loads = [{"asset": "a", "partition": None, "loaded_at": now}]
        elif args[:2] == ("services", "stop"):
            self.up = False
        elif args[:3] == ("migrate", "history", "save"):
            folder = history_dir(self.root)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "loads.json").write_text(json.dumps({"ran": self.ran, "loads": self.loads}))
        elif args[:2] == ("services", "init"):
            if "old" not in self.steps[-1]:
                self.on_init()
            _compose(self.root).write_text("services: {}")
            _service_env(self.root).parent.mkdir(exist_ok=True)
            _service_env(self.root).touch()
        elif args[:2] == ("migrate", "stack-check"):
            return json.dumps({"data": {"exec_service": self.service}})
        return ""

    def sync(self, *, frozen: bool) -> None:
        if not frozen:
            (self.root / "uv.lock").write_text("new lock")
        self._step("sync --frozen" if frozen else "sync")

    def running(self) -> list[str]:
        return self.services if self.up else []

    def enabled(self) -> set[str]:
        return self.turned_on

    def has_containers(self, service: str) -> bool:
        return self.up

    def build(self) -> None:
        self._step("build")

    def run_beside(self, service: str, argv: Sequence[str]) -> None:
        self.up = True
        self._part(argv[1:], service)

    def _part(self, argv: Sequence[str], where: str) -> None:
        folder = move_folder(self.root, argv[2])
        if argv[1] == "stack-export":
            (folder / "tables").mkdir()
            tables = [{**table, "state": "planned", "written": False} for table in self.tables]
        else:
            tables = self.tables
        (folder / "copy.json").write_text(json.dumps({"tables": tables}))
        self._step(f"{where}: {' '.join([*argv[1:2], *argv[3:]])}")


def _compose(root: Path) -> Path:
    return root / ".phlo" / "docker-compose.yml"


def _service_env(root: Path) -> Path:
    return root / ".phlo" / "overrides" / ".env"


def _table(name: str, state: str = "copied", message: str = "") -> dict[str, Any]:
    return {"table_name": name, "state": state, "message": message, "written": True}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name, text in OLD_FILES.items():
        (tmp_path / name).write_text(text)
    _compose(tmp_path).parent.mkdir()
    _compose(tmp_path).write_text("services: {}")
    return tmp_path


def _files(root: Path) -> dict[str, str]:
    return {name: (root / name).read_text() for name in OLD_FILES}


def _record(root: Path) -> MoveRecord:
    return new_record(root, source="small", target="big", stores=("files", "lake"))


def _move(root: Path, commands: RecordedCommands, *, local: bool = False) -> MoveRecord:
    record = _record(root)
    mover = StackMove(root, commands, exec_service="runner")
    mover.move(record, EDIT, replace=False, local=local)
    return record


def test_a_move_exports_with_the_old_packages_and_loads_with_the_new_ones(root: Path) -> None:
    commands = RecordedCommands(root)
    record = _move(root, commands, local=True)
    assert commands.steps == [
        "migrate history save --local --if-any [old packages]",
        "runner: stack-export [old packages]",
        "services stop [old packages]",
        "sync [new packages]",
        "migrate stack-check --json [new packages]",
        "services init --force [new packages]",
        "build [new packages]",
        "runner: stack-import [new packages]",
        "services stop [new packages]",
        f"{START} [new packages]",
    ]
    assert _files(root)["phlo.yaml"] == "new"
    assert record.status == "completed"
    assert moves(root) == [record]
    assert not (move_folder(root, record.id) / "tables").exists()


def test_a_running_stack_is_stopped_before_anything_is_copied(root: Path) -> None:
    commands = RecordedCommands(root, up=True)
    _move(root, commands)
    assert commands.steps[0] == "services stop [old packages]"
    assert not any("history save" in step for step in commands.steps)


@pytest.mark.parametrize("was_up", [False, True])
@pytest.mark.parametrize(
    "fail_at",
    [
        "sync",
        "runner: stack-export --history",
        "migrate stack-check --json",
        "services init --force",
        "build",
        "runner: stack-import",
        START,
    ],
)
def test_a_failed_step_puts_the_project_back(root: Path, fail_at: str, was_up: bool) -> None:
    times = 2 if fail_at == START else 1
    commands = RecordedCommands(root, up=was_up, fail_at=fail_at, times=times)
    with pytest.raises(StackMoveError, match="is as it was: .* broke"):
        _move(root, commands)
    assert _files(root) == OLD_FILES
    assert "sync --frozen [old packages]" in commands.steps
    assert "build [old packages]" in commands.steps
    assert commands.up is was_up
    assert [move.status for move in moves(root)] == ["failed"]
    assert not list((root / ".phlo").rglob("tables"))


def test_a_slow_first_start_does_not_undo_the_move(root: Path) -> None:
    commands = RecordedCommands(root, fail_at=START)
    assert _move(root, commands).status == "completed"
    assert [step.split(" [")[0] for step in commands.steps[-2:]] == [START] * 2


def test_an_interrupted_move_puts_the_project_back(root: Path) -> None:
    class Interrupted(RecordedCommands):
        def run_beside(self, service: str, argv: Sequence[str]) -> None:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _move(root, Interrupted(root))
    assert _files(root) == OLD_FILES


def test_a_table_that_differs_fails_the_move_and_names_the_table(root: Path) -> None:
    commands = RecordedCommands(root)
    commands.tables.append(_table("raw.items", "failed", "price: other total"))
    with pytest.raises(StackMoveError, match="raw.items: price: other total") as caught:
        _move(root, commands)
    assert "raw.orders" not in str(caught.value)
    assert _files(root) == OLD_FILES


def test_one_reason_is_said_once_for_all_its_tables(root: Path) -> None:
    commands = RecordedCommands(root)
    commands.tables = [_table("a", "failed", "no answer"), _table("b", "failed", "no answer")]
    with pytest.raises(StackMoveError, match="copied: a, b: no answer$"):
        _move(root, commands)


@pytest.mark.parametrize("before", [None, "ours"])
def test_a_failed_move_leaves_no_authorization_of_the_new_stack(
    root: Path, before: str | None
) -> None:
    roles = root / "access" / "roles.yaml"
    roles.parent.mkdir(parents=True)
    if before:
        roles.write_text(before)
    commands = RecordedCommands(root, fail_at=START, times=2)
    commands.on_init = lambda: roles.write_text("new")
    with pytest.raises(StackMoveError):
        _move(root, commands)
    assert (roles.read_text() if roles.exists() else None) == before


def test_a_failed_move_leaves_none_of_the_files_it_generated(root: Path) -> None:
    state = root / ".phlo"
    (state / ".gitignore").write_text("*\n")
    commands = RecordedCommands(root, fail_at="build")

    def generate() -> None:
        (state / ".gitignore").write_text("*\n!/runner/\n")
        for name in ("runner/Dockerfile", "mine/Dockerfile"):
            (state / name).parent.mkdir()
            (state / name).write_text("FROM a")
        files = ["phlo.yaml", ".phlo/runner/Dockerfile", ".phlo/mine/Dockerfile"]
        (state / BASELINE).write_text(generation_baseline(root, files))
        (state / "mine/Dockerfile").write_text("FROM mine")

    commands.on_init = generate
    with pytest.raises(StackMoveError):
        _move(root, commands)

    assert (state / ".gitignore").read_text() == "*\n"
    assert not (state / "runner").exists()
    assert (state / "mine/Dockerfile").read_text() == "FROM mine"
    assert (root / "phlo.yaml").read_text() == "old"


def test_the_next_try_may_replace_only_what_a_failed_move_wrote(root: Path) -> None:
    commands = RecordedCommands(root, fail_at=START, times=2)
    commands.tables.append({**_table("raw.kept", "failed"), "written": False})
    commands.tables[-1]["state"] = "skipped"
    with pytest.raises(StackMoveError):
        _move(root, commands)
    assert _record(root).copied == ["raw.orders"]
    _move(root, RecordedCommands(root))
    assert _record(root).copied == []


def test_moving_back_brings_new_loads_to_the_orchestrator_on_this_machine(root: Path) -> None:
    # It ran there, though it had not loaded anything yet.
    _move(root, RecordedCommands(root), local=True)
    back = RecordedCommands(root, up=True)
    record = new_record(root, source="big", target="small", stores=("lake", "files"))
    edit = replace(EDIT, settings=[FileChange("phlo.yaml", "new", "old")])
    StackMove(root, back, exec_service="runner").move(record, edit, replace=True, local=False)
    assert [step.split(" [")[0] for step in back.steps[-3:]] == [
        START,
        "migrate history save",
        "migrate history load --local",
    ]


def test_a_stopped_stack_is_not_taken_for_an_orchestrator_on_this_machine(root: Path) -> None:
    commands = RecordedCommands(root)
    commands.ran = False
    assert _move(root, commands, local=True).local is False


def test_undo_returns_to_the_old_stack_when_nothing_loaded_since(root: Path) -> None:
    commands = RecordedCommands(root)
    commands.loads = [{"asset": "a", "partition": None, "loaded_at": "2020-01-01T00:00:00+00:00"}]
    record = _move(root, commands)
    StackMove(root, commands, exec_service="runner").undo(record)
    assert _files(root) == OLD_FILES
    assert moves(root)[0].status == "undone"
    assert _record(root).copied == ["raw.orders"]


def test_undo_refuses_to_leave_new_loads_behind(root: Path) -> None:
    commands = RecordedCommands(root)
    record = _move(root, commands)
    commands.loads = [
        {"asset": "a", "partition": "2026-01-01", "loaded_at": "2999-01-01T00:00:00+00:00"}
    ]
    before = _files(root)
    with pytest.raises(StackMoveError, match="a for 2026-01-01") as caught:
        StackMove(root, commands, exec_service="runner").undo(record)
    assert "phlo migrate stack small --replace" in caught.value.suggestions[0]
    assert _files(root) == before


def test_undo_sees_what_the_new_stack_loaded_while_it_started(root: Path) -> None:
    commands = RecordedCommands(root)
    commands.load_at_start = True
    record = _move(root, commands)
    with pytest.raises(StackMoveError, match="has loaded data since the move"):
        StackMove(root, commands, exec_service="runner").undo(record)


def test_undo_needs_the_stack_up_to_see_what_it_loaded(root: Path) -> None:
    commands = RecordedCommands(root)
    record = _move(root, commands)
    commands.up = False
    with pytest.raises(StackMoveError, match="not running"):
        StackMove(root, commands, exec_service="runner").undo(record)


def test_a_stack_on_this_machine_moves_to_one_with_services(root: Path) -> None:
    _compose(root).unlink()
    commands = RecordedCommands(root)
    record = _record(root)
    StackMove(root, commands, exec_service=None).move(record, EDIT, replace=False, local=False)
    assert commands.steps == [
        "here: stack-export --history [old packages]",
        "sync [new packages]",
        "migrate stack-check --json [new packages]",
        "services init --force [new packages]",
        "build [new packages]",
        "runner: stack-import [new packages]",
        "services stop [new packages]",
        f"{START} [new packages]",
    ]
    StackMove(root, commands, exec_service="runner").undo(record)
    assert _files(root) == OLD_FILES
    assert not _compose(root).exists()
    # phlo reads this file, so the new stack's settings must not stay in it.
    assert not _service_env(root).exists()
    assert not commands.up


def test_a_stack_with_services_moves_to_this_machine_and_back(root: Path) -> None:
    commands = RecordedCommands(root, up=True)
    commands.service = None
    _service_env(root).parent.mkdir()
    _service_env(root).write_text("PORT=1")
    record = _record(root)
    StackMove(root, commands, exec_service="runner").move(record, EDIT, replace=False, local=False)
    assert commands.steps[-1] == "here: stack-import [new packages]"
    assert not commands.up
    assert not _compose(root).exists()
    assert not _service_env(root).exists()
    # Nothing has to be running to see what this machine loaded.
    StackMove(root, commands, exec_service=None).undo(record)
    assert commands.up
    assert _compose(root).exists()
    assert _service_env(root).read_text() == "PORT=1"


@pytest.mark.parametrize("up", [True, False])
def test_services_that_need_no_containers_run_after_the_move_when_the_stack_did(
    root: Path, up: bool
) -> None:
    commands = RecordedCommands(root, up=up)
    commands.service, commands.processes = None, True
    move = StackMove(root, commands, exec_service="runner")
    move.move(_record(root), EDIT, replace=False, local=False)
    assert commands.up is up
    assert not _compose(root).exists()


@pytest.mark.parametrize("running", [True, False])
def test_observatory_is_added_where_a_stack_has_it_only_when_asked(
    root: Path, running: bool
) -> None:
    commands = RecordedCommands(root, up=True)
    commands.service, commands.processes = None, True
    if running:
        commands.services = ["postgres", "observatory"]
    else:  # Stopped by hand, it is still in phlo.yaml and starts with the rest.
        commands.turned_on = {"observatory"}
    record = _record(root)
    StackMove(root, commands, exec_service="runner").move(record, EDIT, replace=False, local=False)
    assert commands.steps[-2:] == [
        "services add observatory --no-start [new packages]",
        f"{START} [new packages]",
    ]


def test_what_ran_as_processes_runs_in_containers_after_the_move_and_going_back(
    root: Path,
) -> None:
    commands = RecordedCommands(root, up=True)
    move, record = StackMove(root, commands, exec_service="runner"), _record(root)
    for go in (
        lambda: move.move(record, EDIT, replace=False, local=False),
        lambda: move.undo(record),
    ):
        note_stopped(root, ["postgres", "observatory"])
        go()
        assert stopped_processes(root) == []


def test_a_failed_move_keeps_why(root: Path) -> None:
    with pytest.raises(StackMoveError):
        _move(root, RecordedCommands(root, fail_at="build"))
    (kept,) = moves(root)
    assert (kept.status, kept.error) == ("failed", "build broke")
    assert kept.finished_at


def test_only_images_with_the_projects_packages_are_built(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = {
        "worker": {"build": {"context": "."}},
        "web": {"build": {"context": "."}, "image": "published:1"},
        "store": {"image": "store:1"},
        "api": {"build": {"context": "."}, "profiles": ["api"]},
        "extra": {"build": {"context": "."}, "profiles": ["extra"]},
    }
    (root / "phlo.yaml").write_text("services: {api: {enabled: true}}\n")
    _compose(root).write_text(json.dumps({"services": services}))
    commands = ProjectCommands(root, "uv")
    built: list[str] = []

    def build(names: Sequence[str]) -> CommandResult:
        built.extend(names)
        return CommandResult(1, "", "no space left")

    monkeypatch.setattr(commands._stack, "build", build)
    with pytest.raises(StackMoveError, match="no space left"):
        commands.build()
    assert built == ["worker", "api"]


def test_a_failed_move_of_a_split_project_puts_every_file_back(root: Path) -> None:
    files = {"phlo.yaml": "include: [conf/*.yaml]\n", "conf/env.yaml": "env: {A: 1}\n"}
    (root / "conf").mkdir()
    for name, text in files.items():
        (root / name).write_text(text)
    edit = StackEdit(
        settings=[FileChange("conf/env.yaml", files["conf/env.yaml"], "env: {A: 2}\n")],
        pyproject="new packages",
    )
    commands = RecordedCommands(root, fail_at=START, times=2)
    mover = StackMove(root, commands, exec_service=None)
    with pytest.raises(StackMoveError):
        mover.move(_record(root), edit, replace=False, local=False)
    assert {name: (root / name).read_text() for name in files} == files


def test_a_move_keeps_what_someone_wrote_in_the_settings_during_it(root: Path) -> None:
    commands = RecordedCommands(root)
    (root / "phlo.yaml").write_text("edited")
    with pytest.raises(StackMoveError, match="was edited in the meantime"):
        _move(root, commands)
    assert _files(root) == {**OLD_FILES, "phlo.yaml": "edited"}
