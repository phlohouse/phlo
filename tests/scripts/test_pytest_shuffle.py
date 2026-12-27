"""Tests for the file-level pytest shuffle plugin."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(tmp_path: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.pytest_shuffle",
            "-v",
            str(tmp_path),
            *extra_args,
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PYTEST_ADDOPTS": "",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_shuffle_files_reorders_files_deterministically_and_preserves_intra_file_order(
    tmp_path: Path,
) -> None:
    for letter in "abcdef":
        (tmp_path / f"test_{letter}.py").write_text(
            "def test_first():\n    pass\ndef test_second():\n    pass\n",
            encoding="utf-8",
        )

    first = _run(tmp_path, "--shuffle-files", "--shuffle-seed=42")
    second = _run(tmp_path, "--shuffle-files", "--shuffle-seed=42")
    other = _run(tmp_path, "--shuffle-files", "--shuffle-seed=99")
    assert first.returncode == 0, first.stdout + first.stderr
    assert "pytest_shuffle: file order shuffled with --shuffle-seed=42" in first.stdout

    def executed(result: subprocess.CompletedProcess[str]) -> list[str]:
        return [line.split(" ", 1)[0] for line in result.stdout.splitlines() if "::test_" in line]

    order_a = executed(first)
    order_b = executed(second)
    order_c = executed(other)
    assert order_a == order_b
    assert order_a != order_c
    # Within each file, test_first always precedes test_second.
    for letter in "abcdef":
        i_first = order_a.index(f"test_{letter}.py::test_first")
        i_second = order_a.index(f"test_{letter}.py::test_second")
        assert i_second == i_first + 1


def test_shuffle_files_propagates_generated_seed_across_xdist_workers(tmp_path: Path) -> None:
    for letter in "abcdef":
        (tmp_path / f"test_{letter}.py").write_text(
            "def test_first():\n    pass\ndef test_second():\n    pass\n",
            encoding="utf-8",
        )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTEST_ADDOPTS": "",
    }
    env.pop("PHLO_PYTEST_SHUFFLE_SEED", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=",
            "-p",
            "scripts.pytest_shuffle",
            "--shuffle-files",
            "-n",
            "2",
            "--dist",
            "loadfile",
            "-v",
            str(tmp_path),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pytest_shuffle: file order shuffled with --shuffle-seed=" in result.stdout
    assert "12 passed" in result.stdout
