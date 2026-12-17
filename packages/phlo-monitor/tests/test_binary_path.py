"""Finding the monitor's screen for this machine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from phlo_monitor import screen as phlo_monitor


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("linux", "x86_64", "linux-amd64"),
        ("linux", "aarch64", "linux-arm64"),
        ("darwin", "arm64", "darwin-arm64"),
        ("win32", "AMD64", "windows-amd64"),
    ],
)
def test_target_names_the_platform_as_the_wheel_does(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str
) -> None:
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(phlo_monitor.platform, "machine", lambda: machine)
    assert phlo_monitor.target() == expected


def test_an_unknown_machine_has_no_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phlo_monitor.platform, "machine", lambda: "riscv64")
    with pytest.raises(phlo_monitor.ScreenMissing, match="riscv64"):
        phlo_monitor.target()


def test_a_shipped_screen_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    shipped = tmp_path / "bin" / phlo_monitor.target() / phlo_monitor._name()
    shipped.parent.mkdir(parents=True)
    shipped.write_bytes(b"")
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path)
    assert phlo_monitor.binary_path() == shipped


def test_without_a_screen_or_source_it_says_how_to_get_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path)
    monkeypatch.setattr(phlo_monitor, "_SOURCE", tmp_path / "go")
    with pytest.raises(phlo_monitor.ScreenMissing, match="Reinstall phlo"):
        phlo_monitor.binary_path()


def test_a_checkout_without_go_says_to_install_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "go"
    source.mkdir()
    (source / "go.mod").write_text("module x\n")
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path / "pkg")
    monkeypatch.setattr(phlo_monitor, "_SOURCE", source)
    monkeypatch.setattr(phlo_monitor.shutil, "which", lambda name: None)
    with pytest.raises(phlo_monitor.ScreenMissing, match="Install Go"):
        phlo_monitor.binary_path()


def _checkout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, go_script: str) -> Path:
    source = tmp_path / "go"
    source.mkdir()
    (source / "go.mod").write_text("module x\n")
    (source / "main.go").write_text("package main\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    go = tools / "go"
    go.write_text("#!/bin/sh\n" + go_script)
    go.chmod(0o755)
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path / "pkg")
    monkeypatch.setattr(phlo_monitor, "_SOURCE", source)
    monkeypatch.setattr(phlo_monitor.shutil, "which", lambda name: str(go))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return source


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_checkout_compiles_once_per_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The fake go writes its -o target and counts its runs.
    source = _checkout(monkeypatch, tmp_path, 'echo run >> "$(dirname "$0")/runs"\ntouch "$4"\n')
    built = phlo_monitor.binary_path()
    assert built.is_file()
    assert built.parent.parent == tmp_path / "cache" / "phlo-monitor"
    assert phlo_monitor.binary_path() == built
    assert (tmp_path / "tools" / "runs").read_text().count("run") == 1
    (source / "main.go").write_text("package main // changed\n")
    assert phlo_monitor.binary_path() != built


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_failed_compile_says_why(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _checkout(monkeypatch, tmp_path, 'echo "main.go:1: syntax error" >&2\nexit 1\n')
    with pytest.raises(phlo_monitor.ScreenMissing, match="syntax error"):
        phlo_monitor.binary_path()
