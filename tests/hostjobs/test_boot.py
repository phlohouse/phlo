"""What phlo runs when the computer starts, in the crontab or in Task Scheduler."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from phlo.hostjobs import boot


class _Crontab:
    def __init__(self, text: str | None) -> None:
        self.text = text
        self.writes = 0

    def __call__(self, args: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        if args == ["crontab", "-l"]:
            if self.text is None:
                return subprocess.CompletedProcess(args, 1, "", "no crontab for user\n")
            return subprocess.CompletedProcess(args, 0, self.text + "\n", "")
        assert args == ["crontab", "-"]
        self.text = options["input"].rstrip("\n")
        self.writes += 1
        return subprocess.CompletedProcess(args, 0, "", "")


def test_a_project_has_one_line_for_each_command(tmp_path: Path) -> None:
    table = _Crontab(None)
    entry = boot.install(tmp_path, boot.HELPER, run=table, windows=False).entry
    assert entry and entry.startswith("@reboot cd ") and "-m phlo helper start" in entry
    other = "0 1 * * * echo other"
    table.text = f"{other}\n{table.text}"
    boot.install(tmp_path, boot.HELPER, run=table, windows=False)
    assert table.writes == 1  # It was there already, and macOS asks before a write.
    boot.install(tmp_path, boot.SERVICES, run=table, windows=False)
    boot.install(tmp_path / "more", boot.HELPER, run=table, windows=False)
    assert len(table.text.splitlines()) == 4
    assert boot.installed(tmp_path, boot.HELPER, run=table, windows=False).entry == entry

    assert boot.remove(tmp_path, boot.HELPER, run=table, windows=False) is True
    assert boot.remove(tmp_path, boot.HELPER, run=table, windows=False) is False
    assert table.text.splitlines()[0] == other and len(table.text.splitlines()) == 3


def test_a_crontab_that_cannot_be_read_is_not_replaced(tmp_path: Path) -> None:
    def refused(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert args == ["crontab", "-l"], "the user's other jobs would be lost"
        return subprocess.CompletedProcess(args, 1, "", "user is not allowed to use cron\n")

    with pytest.raises(boot.BootError, match="not allowed to use cron"):
        boot.install(tmp_path, boot.HELPER, run=refused, windows=False)


def test_a_computer_without_cron(tmp_path: Path) -> None:
    def missing(*_: Any, **__: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("crontab")

    with pytest.raises(boot.NoCronError, match="no cron"):
        boot.install(tmp_path, boot.HELPER, run=missing, windows=False)
    assert boot.installed(tmp_path, boot.HELPER, run=missing, windows=False).entry is None
    assert boot.remove(tmp_path, boot.HELPER, run=missing, windows=False) is False


def test_the_line_escapes_percent_and_passes_the_engines_environment(tmp_path: Path) -> None:
    env = {"PATH": "/opt/homebrew/bin:/usr/bin", "DOCKER_HOST": "unix:///x.sock", "HOME": "/h"}
    line = boot.cron_line(tmp_path / "50%", boot.HELPER, env)
    assert "50\\%" in line and "50%" not in line.replace("50\\%", "")
    assert "PATH=/opt/homebrew/bin:/usr/bin" in line
    assert "DOCKER_HOST=unix:///x.sock" in line
    assert "HOME=" not in line
    assert boot.given_after_boot({**env, "KEY": "secret"}) == env


def test_windows(tmp_path: Path) -> None:
    asked: list[list[str]] = []

    def schtasks(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        asked.append(args)
        return subprocess.CompletedProcess(args, len(asked) > 3, "", "Access is denied.")

    name = boot.install(tmp_path, boot.HELPER, run=schtasks, windows=True).entry
    assert boot.installed(tmp_path, boot.HELPER, run=schtasks, windows=True).entry == name
    assert boot.remove(tmp_path, boot.HELPER, run=schtasks, windows=True) is True
    assert [args[1] for args in asked] == ["/Create", "/Query", "/Delete"]
    assert asked[0][-2:] == ["/SC", "ONLOGON"] and all(name in args for args in asked)
    with pytest.raises(boot.BootError, match="Access is denied"):
        boot.install(tmp_path, boot.HELPER, run=schtasks, windows=True)
