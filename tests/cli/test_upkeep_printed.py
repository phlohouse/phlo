"""What `phlo upkeep` and `phlo upgrade check` print and change."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.cli.commands import helper as helper_commands
from phlo.cli.commands.upgrade import upgrade_group
from phlo.cli.commands.upkeep import upkeep_group
from phlo.config.project import clear_config_cache
from phlo.hostjobs import helper, store, upkeep
from phlo.upgrade.engine import UpgradeError

Shown = Callable[..., str]
LOOKED = {"now": "0.20.0", "newest": "0.21.0", "newer": True, "packages": ["phlo"]}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    (tmp_path / ".phlo").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        store, "helper_state", lambda _root: SimpleNamespace(is_there=True, version="0.20.0")
    )
    clear_config_cache()
    return tmp_path


def _run(*args: str) -> str:
    result = CliRunner().invoke(upkeep_group, [*args])
    assert result.exit_code == 0, result.output
    return result.output


def _job(name: str) -> dict:
    found = json.loads(_run("status", "--json"))["data"]
    return next(job for job in found["jobs"] if job["name"] == name)


def test_it_lists_each_job_with_its_time(project: Path) -> None:
    said = _run()
    assert "updates   Look for a phlo update  every day at 07:00" in said
    assert "backups   Back up the lakehouse   off" in said
    assert "Times are in UTC." in said


def test_tidying_keeps_its_days_when_its_time_changes(project: Path) -> None:
    settings = "name: shop\nschedules:\n  tidy: {cron: 0 4 * * 0, keep_days: 30}\n"
    (project / "phlo.yaml").write_text(settings, encoding="utf-8")
    _run("set", "tidy", "--at", "0 5 * * *")
    assert _job("tidy")["cron"] == "0 5 * * *"
    assert "keep_days: 30" in (project / "phlo.yaml").read_text("utf-8")
    _run("set", "tidy", "--off")
    assert _job("tidy")["cron"] is None
    _run("set", "old-data", "--off")
    assert "old_data: never" in (project / "phlo.yaml").read_text("utf-8")
    _run("set", "old-data")
    assert _job("old-data")["cron"] == "17 3 * * *"


def test_a_job_gets_another_time_and_is_turned_off_and_on(project: Path) -> None:
    assert "every Monday at 07:00" in _run("set", "updates", "--at", "0 7 * * 1")
    assert _job("updates")["cron"] == "0 7 * * 1"
    assert "Look for a phlo update: off" in _run("set", "updates", "--off")
    assert _job("updates")["cron"] is None
    _run("set", "updates")
    assert _job("updates")["cron"] == "0 7 * * *"


def _settings(name: str) -> Any:
    found = json.loads(_run("status", "--json"))["data"]["watches"]
    return next(one["settings"] or one["when"] for one in found if one["name"] == name)


def test_what_it_does_about_problems_is_turned_on_changed_and_off(project: Path) -> None:
    assert _settings("look-into") is None
    said = _run("set", "look-into", "--after", "1h")
    assert "Look into new problems: 1 hour after a problem starts" in said
    assert "phlo assistant" in said  # Flo itself is still off.
    _run("set", "look-into", "--most", "2")
    assert _settings("look-into") == {"after_minutes": 60, "most_a_day": 2}

    assert "sets it up" not in _run("set", "make-issues", "--in", "github:acme/shop-data")
    _run("set", "make-issues", "--after", "2d")
    assert _settings("make-issues") == {
        "tracker": "github",
        "place": "acme/shop-data",
        "after_hours": 48,
        "most_a_day": 5,
    }
    _run("set", "close-issues")
    assert _settings("close-issues") == "When the problem is over"

    for name in ("look-into", "make-issues", "close-issues"):
        assert ": off" in _run("set", name, "--off")
        assert _settings(name) is None
    assert "Make issues" in _run()


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (["set", "dinner", "--off"], "phlo has no job dinner"),
        (["set", "updates", "--at", "at seven"], "at seven"),
        (["set", "updates", "--at", "0 7 * * *", "--off"], "--off goes with nothing else"),
        (["set", "look-into", "--at", "0 7 * * *"], "has no time of day"),
        (["set", "look-into", "--after", "soon"], "--after takes a time"),
        (["set", "updates", "--after", "10m"], "updates takes --at or --off"),
        (["set", "make-issues"], "Say where the issues go"),
        (["set", "make-issues", "--in", "github:a/b", "--after", "90m"], "whole hours"),
        (["set", "close-issues", "--most", "2"], "close-issues takes only --off"),
        (["run", "look-into"], "starts by itself"),
        (["run", "dinner"], "phlo has no job dinner"),
    ],
)
def test_it_says_what_is_wrong(project: Path, args: list[str], says: str) -> None:
    before = (project / "phlo.yaml").read_text("utf-8")
    result = CliRunner().invoke(upkeep_group, args)
    assert result.exit_code != 0
    assert says in result.output
    assert (project / "phlo.yaml").read_text("utf-8") == before


def test_a_job_can_be_done_now(project: Path) -> None:
    assert "phlo does it now" in _run("run", "updates")
    assert [job.kind for job in store.recent(project, 5)] == ["upgrades.check"]


def test_without_the_helper_it_says_that_nothing_happens(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store, "helper_state", lambda _root: None)
    assert "phlo helper start" in _run()
    result = CliRunner().invoke(upkeep_group, ["run", "updates"])
    assert result.exit_code != 0
    assert "helper does not run" in result.output
    (project / "phlo.yaml").write_text("name: shop\nhelper: false\n", encoding="utf-8")
    assert "phlo.yaml says `helper: false`" in _run()


@pytest.mark.parametrize(
    ("settings", "starts"),
    [
        ("", True),
        ("upkeep: {updates: never, old_data: never}\n", False),
        ("backup: {schedule: 0 2 * * *}\n", True),
        ("helper: false\n", False),
    ],
)
def test_starting_the_services_starts_the_helper_when_it_has_work(
    project: Path, monkeypatch: pytest.MonkeyPatch, settings: str, starts: bool
) -> None:
    (project / "phlo.yaml").write_text(f"name: shop\n{settings}", encoding="utf-8")
    monkeypatch.delenv(helper.JOB_ENV, raising=False)
    started: list[Path] = []
    monkeypatch.setattr(helper, "ensure_running", started.append)
    helper_commands.start_with_services(project, ["postgres"])
    assert bool(started) is starts


def test_looking_for_an_update_is_told_and_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.upgrade.check.look_for_newer", lambda _root: LOOKED)
    result = CliRunner().invoke(upgrade_group, ["check"])
    assert result.exit_code == 0, result.output
    assert "There is a newer phlo: 0.21.0" in result.output
    assert "phlo upgrade plan" in result.output

    same = {**LOOKED, "newest": "0.20.0", "newer": False}
    monkeypatch.setattr("phlo.upgrade.check.look_for_newer", lambda _root: same)
    result = CliRunner().invoke(upgrade_group, ["check"])
    assert "phlo 0.20.0 is the newest that this project accepts" in result.output

    def silent(_root: Path) -> None:
        raise UpgradeError("nobody answered")

    monkeypatch.setattr("phlo.upgrade.check.look_for_newer", silent)
    result = CliRunner().invoke(upgrade_group, ["check"])
    assert result.exit_code != 0
    assert "nobody answered" in result.output


def test_a_failed_job_says_why(project: Path) -> None:
    moment = datetime(2026, 12, 31, 7, 0, tzinfo=UTC)
    upkeep.Clock(project).finished(
        store.Job(
            id="a" * 32,
            kind="upgrades.check",
            details={},
            asked_by=upkeep.ASKED_BY,
            asked_at=moment,
            started_at=moment,
            finished_at=moment,
            state="failed",
            said="No network.",
        )
    )
    said = _run()
    assert "did not work, 31 Dec 07:00" in said
    assert "Look for a phlo update: No network." in said
