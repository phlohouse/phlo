"""Finding the monitor's screen for this machine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import phlo_monitor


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
