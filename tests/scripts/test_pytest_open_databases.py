"""The plugin tells who opened a database, in the test that fails because of it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(sys.version_info < (3, 13), reason="Python says nothing of it before 3.13")
def test_the_test_that_left_a_database_open_is_named(tmp_path: Path) -> None:
    (tmp_path / "test_a.py").write_text(
        "import sqlite3\n"
        "def test_tidy():\n"
        "    sqlite3.connect(':memory:').close()\n"
        "def test_forgets():\n"
        "    kept = [sqlite3.connect(':memory:')]\n"
        "    kept.append(kept)\n"
        "def test_unlucky():\n"
        "    import gc\n"
        "    gc.collect()\n"
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "scripts.pytest_open_databases"]
        + ["-W", "error", "-q", str(tmp_path)],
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
    assert "FAILED test_a.py::test_unlucky" in result.stdout, result.stdout
    assert "1 failed, 2 passed" in result.stdout
    assert "Opened in test_a.py::test_forgets, on MainThread:" in result.stdout
    assert "test_a.py:5 in test_forgets" in result.stdout
    assert "test_tidy, on" not in result.stdout
