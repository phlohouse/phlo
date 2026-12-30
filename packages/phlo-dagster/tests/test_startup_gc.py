"""The collector pause around definition loading."""

from __future__ import annotations

import gc
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from phlo_dagster import startup_gc

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def _collector_restored() -> Iterator[None]:
    was_enabled = gc.isenabled()
    # An earlier test in this worker may have loaded definitions, which freezes
    # the loaded objects; start each test from an empty permanent generation.
    startup_gc._paused = False
    gc.unfreeze()
    yield
    startup_gc._paused = False
    gc.unfreeze()
    if was_enabled:
        gc.enable()
    else:
        gc.disable()


def test_pause_then_resume_freezes_the_loaded_objects_and_collects_again() -> None:
    gc.enable()
    startup_gc.pause()
    assert not gc.isenabled()

    startup_gc.resume()

    assert gc.isenabled()
    assert gc.get_freeze_count() > 0


def test_resume_without_pause_leaves_the_collector_alone() -> None:
    gc.disable()

    startup_gc.resume()

    assert not gc.isenabled()
    assert gc.get_freeze_count() == 0


def test_a_collector_someone_else_turned_off_stays_off() -> None:
    gc.disable()
    startup_gc.pause()

    startup_gc.resume()

    assert not gc.isenabled()


def test_resume_runs_once() -> None:
    gc.enable()
    startup_gc.pause()
    startup_gc.resume()
    gc.unfreeze()

    startup_gc.resume()

    assert gc.get_freeze_count() == 0


def test_the_entry_point_module_loads_without_dagster() -> None:
    """``python -m`` imports the module before ``__main__`` pauses the collector.

    Dagster must load after the pause, so the module and its package import
    nothing heavy.
    """
    code = "import sys, phlo_dagster.tagged_materialize; print('dagster' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
