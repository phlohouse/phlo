"""The release refuses a phlo-observatory wheel that cannot serve."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_observatory_wheel",
    Path(__file__).resolve().parents[2] / "scripts/check_observatory_wheel.py",
)
assert SPEC and SPEC.loader
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

COMPLETE = (*check.REQUIRED, f"{check.ASSETS}assets/index.js")


def _wheel(folder: Path, files: tuple[str, ...], version: str = "1.0") -> None:
    with zipfile.ZipFile(folder / f"phlo_observatory-{version}-py3-none-any.whl", "w") as archive:
        for name in files:
            archive.writestr(name, "x")


def test_a_wheel_with_the_built_server_passes(tmp_path: Path) -> None:
    _wheel(tmp_path, COMPLETE)
    assert check.main([str(tmp_path)]) == 0


@pytest.mark.parametrize("left_out", COMPLETE)
def test_a_wheel_without_part_of_the_server_fails(
    tmp_path: Path, left_out: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _wheel(tmp_path, tuple(name for name in COMPLETE if name != left_out))
    assert check.main([str(tmp_path)]) == 1
    assert "cannot serve Observatory" in capsys.readouterr().out


def test_no_wheel_or_two_is_an_error(tmp_path: Path) -> None:
    assert check.main([str(tmp_path)]) == 1
    _wheel(tmp_path, COMPLETE)
    _wheel(tmp_path, COMPLETE, version="1.1")
    assert check.main([str(tmp_path)]) == 1
