"""The worker's launcher: who gets a process, who is given up on."""

from __future__ import annotations

import threading
import time

import pytest
import sqlalchemy as sa
from phlo.capabilities.specs import PartitionSpec
from phlo.config.source_files import project_files
from phlo.runs.normal import level_of

from phlo_dbos import reporting, worker
from phlo_dbos.engine import launch_lock


class _Process:
    started: list[str] = []

    def __init__(self, command, **_options):
        self.launch_id = command[-1]
        self.started.append(self.launch_id)

    def poll(self):
        return None


@pytest.fixture
def launcher(shop, monkeypatch, asset):
    monkeypatch.setattr(_Process, "started", [])
    monkeypatch.setattr(worker.subprocess, "Popen", _Process)
    monkeypatch.setattr(reporting, "run_ended", lambda *_args: None)
    shop.add(asset("a"))
    return worker.Launcher(shop.store, shop.locks, limit=2)


def _set(shop, launch: str, **values) -> None:
    from phlo_dbos.store import launches

    with shop.store._db.begin() as db:
        db.execute(sa.update(launches).where(launches.c.launch_id == launch).values(**values))


def test_only_so_many_launches_run_at_once(shop, launcher):
    waiting = [shop.plan("a") for _ in range(3)]
    launcher.tick()
    launcher.tick()
    assert _Process.started == waiting[:2]


def test_a_launch_somebody_is_running_is_left_alone(shop, launcher):
    launch = shop.plan("a")
    assert shop.locks.acquire(launch_lock(launch))
    launcher.tick()
    assert _Process.started == []


def test_a_schedules_launch_goes_on_however_old_it_is(shop, launcher):
    launch = shop.plan("a")
    _set(
        shop,
        launch,
        starts=1,
        state="running",
        origin="schedule",
        source="schedule:0 * * * *",
        created_at=time.time() - 3 * 86400,
    )
    launcher.tick()
    assert _Process.started == [launch]


@pytest.mark.parametrize(
    "name", [".env", ".env.local", "overrides/.env", "secrets/.env", "secrets.sops.env"]
)
def test_every_file_with_settings_counts_as_a_change(tmp_path, name):
    from phlo.config.layout import SHARED_LAYOUT_MARKER

    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER, encoding="utf-8")
    before = project_files(tmp_path)
    path = tmp_path / ".phlo" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("A=1", encoding="utf-8")
    assert project_files(tmp_path) != before


def test_an_interrupted_launch_goes_on_unless_it_is_old_or_keeps_dying(shop, launcher):
    recent, old, broken = shop.plan("a"), shop.plan("a"), shop.plan("a")
    _set(shop, recent, starts=1, state="running")
    _set(shop, old, starts=1, state="running", created_at=time.time() - 2 * 86400)
    _set(shop, broken, starts=worker.MAX_STARTS, state="running")
    launcher.tick()
    assert _Process.started == [recent]
    assert shop.store.launch(broken)["state"] == "failed"
    assert shop.store.launch(old)["state"] == "running"


def test_stopping_a_launch_on_request_does_not_count_as_dying(shop, launcher):
    launch = shop.plan("a")
    _set(shop, launch, starts=worker.MAX_STARTS, stops=1, state="running")
    launcher.tick()
    assert _Process.started == [launch]


def test_giving_up_reports_only_the_runs_it_ended(shop, launcher, monkeypatch, asset):
    shop.add(asset("daily", partitions=PartitionSpec(kind="daily")))
    launch = shop.plan("daily", partitions=("2026-01-01", "2026-01-02"))
    first, second = (run["run_id"] for run in shop.store.runs_of(launch))
    shop.store.finish_run(first, "failed")
    _set(shop, launch, starts=worker.MAX_STARTS, state="running")
    reported = []
    monkeypatch.setattr(reporting, "run_ended", lambda run, _assets: reported.append(run["run_id"]))
    launcher.tick()
    assert reported == [second]


@pytest.mark.parametrize("folder", ["shop", "logs/target"])
def test_only_the_projects_own_files_count_as_a_change(tmp_path, folder):
    tmp_path = tmp_path / folder
    (tmp_path / "workflows" / "dbt" / "target").mkdir(parents=True)
    (tmp_path / "workflows" / "a.py").write_text("x = 1", encoding="utf-8")
    before = project_files(tmp_path)
    (tmp_path / "workflows" / "dbt" / "target" / "manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / "workflows" / "dbt" / "profiles.yml").write_text("{}", encoding="utf-8")
    assert project_files(tmp_path) == before
    (tmp_path / "workflows" / "a.py").write_text("x = 22", encoding="utf-8")
    assert project_files(tmp_path) != before


def test_a_worker_whose_command_was_killed_ends(monkeypatch, capsys):
    """It stayed, kept the next worker out, and nothing showed that it ran."""
    parents = iter([100, 100, 1])
    monkeypatch.setattr(worker.os, "getppid", lambda: next(parents))
    monkeypatch.setattr(worker, "TICK_SECONDS", 0.0)
    stopping = threading.Event()
    worker._stop_without(100, stopping)
    assert stopping.wait(5)
    assert "is gone" in capsys.readouterr().out


def test_a_worker_whose_command_was_killed_while_it_started_ends(monkeypatch):
    """Its parent is another process before it first looks."""
    monkeypatch.setattr(worker.os, "getppid", lambda: 1)
    stopping = threading.Event()
    worker._stop_without(100, stopping)
    assert stopping.wait(5)


def test_a_workflows_folder_with_another_name_is_watched(tmp_path):
    folder = tmp_path / "flows"
    folder.mkdir()
    before = project_files(tmp_path, folder)
    (folder / "orders.py").write_text("x = 1\n")
    assert project_files(tmp_path, folder) != before


def test_a_killed_worker_is_a_problem_in_its_log(monkeypatch, capsys):
    ends = iter([-9, 1])

    class Child:
        def __init__(self, *_args, **_options):
            pass

        def wait(self):
            return next(ends)

    monkeypatch.setattr(worker.subprocess, "Popen", Child)
    monkeypatch.setattr(worker, "_AGAIN_SECONDS", 0)
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    assert worker.supervise() == 1
    said = capsys.readouterr().out.strip()
    assert "The worker was killed (signal 9)" in said
    assert level_of(said) == "warn"
