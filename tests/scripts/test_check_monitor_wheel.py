"""The release check that the phlo-monitor wheel carries every platform's screen."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "check_monitor_wheel", ROOT / "scripts" / "check_monitor_wheel.py"
)
assert SPEC is not None and SPEC.loader is not None
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


def _wheel(directory: Path, platforms: tuple[str, ...], mode: int = 0o755) -> Path:
    wheel = directory / "phlo_monitor-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("phlo_monitor/__init__.py", "")
        for platform in platforms:
            name = "phlo-monitor.exe" if platform.startswith("windows") else "phlo-monitor"
            info = zipfile.ZipInfo(f"phlo_monitor/bin/{platform}/{name}")
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, b"\0")
    return wheel


def test_a_complete_wheel_passes(tmp_path: Path) -> None:
    _wheel(tmp_path, check.PLATFORMS)
    assert check.main([str(tmp_path)]) == 0


def test_a_wheel_built_without_go_fails(tmp_path: Path, capsys) -> None:
    _wheel(tmp_path, ())
    assert check.main([str(tmp_path)]) == 1
    assert "linux-amd64" in capsys.readouterr().out


def test_a_screen_that_cannot_run_counts_as_missing(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path, check.PLATFORMS, mode=0o644)
    assert check.missing_screens(wheel) == list(check.PLATFORMS)


def test_no_wheel_fails(tmp_path: Path) -> None:
    assert check.main([str(tmp_path)]) == 1
