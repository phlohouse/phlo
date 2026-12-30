"""Tests for the note that stops a backfill whose days a command starts one by one."""

from __future__ import annotations

import os
import threading
import time
from typing import TYPE_CHECKING

import pytest

from phlo.orchestrators import backfill_stops
from phlo.orchestrators.backfill_stops import FOLDER, note_stop, read_note, stoppable

if TYPE_CHECKING:
    from pathlib import Path


def test_a_note_ends_the_work_and_going_on_takes_it_back(tmp_path: Path) -> None:
    asked = threading.Event()
    with stoppable(tmp_path, "load", interrupt=asked.set):
        assert read_note(tmp_path, "load").stopped_at is None
        note_stop(tmp_path, "load")
        assert asked.wait(10)
    assert read_note(tmp_path, "load").stopped_at is not None

    with stoppable(tmp_path, "load", resumed=True, interrupt=pytest.fail):
        note = read_note(tmp_path, "load")
        assert note.stopped_at is None and note.resumed_at is not None


def test_work_that_ends_leaves_a_note(tmp_path: Path) -> None:
    with pytest.raises(KeyboardInterrupt), stoppable(tmp_path, "load"):
        raise KeyboardInterrupt
    assert read_note(tmp_path, "load").stopped_at is not None
    with stoppable(tmp_path, "whole"):
        pass
    assert read_note(tmp_path, "whole").stopped_at is not None
    with stoppable(tmp_path, None):
        pass
    assert sorted(path.name for path in (tmp_path / FOLDER).iterdir()) == [
        "load.json",
        "whole.json",
    ]


@pytest.mark.parametrize("said", ["", "[]", '{"stopped_at": "yesterday"}', '{"stopped_at": 1}'])
def test_a_damaged_note_says_nothing(tmp_path: Path, said: str) -> None:
    (tmp_path / FOLDER).mkdir(parents=True)
    (tmp_path / FOLDER / "load.json").write_text(said, encoding="utf-8")
    assert read_note(tmp_path, "load") == backfill_stops.BackfillNote()


def test_an_id_from_outside_cannot_leave_the_folder(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no ID"):
        note_stop(tmp_path, "../../secrets")
    assert read_note(tmp_path, "../../secrets").stopped_at is None


def test_old_notes_go(tmp_path: Path) -> None:
    note_stop(tmp_path, "old")
    long_ago = time.time() - 40 * 86_400
    os.utime(tmp_path / FOLDER / "old.json", (long_ago, long_ago))
    note_stop(tmp_path, "new")
    assert [path.name for path in (tmp_path / FOLDER).iterdir()] == ["new.json"]
