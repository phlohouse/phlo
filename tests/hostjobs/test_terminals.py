"""A terminal runs a real shell, passes on both sides, and ends when it should."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("termios", reason="a terminal needs macOS or Linux")

from typing import TYPE_CHECKING

from phlo.hostjobs import store, terminal_process, terminals
from phlo.hostjobs.helper import Helper

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

ON = "name: shop\nterminal:\n  enabled: true\n"
SIZE = terminals.Size(columns=90, rows=20)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setattr(terminal_process, "_CHECK_EVERY", 0.05)
    (tmp_path / "phlo.yaml").write_text(ON)
    return tmp_path


@pytest.fixture
def helper(root: Path) -> Iterator[Helper]:
    helper = Helper(root)
    yield helper
    # Every shell of a test ends with it, whatever happened in between.
    (root / "phlo.yaml").write_text("name: shop\n")
    for one in terminals.everything(root):
        _until(lambda one=one: terminals.find(root, one.id).ended_at)
    for process in helper._terminals:
        process.terminate()
        process.wait(timeout=10)


def _until(what: Callable[[], object], within: float = 20.0) -> None:
    end = time.monotonic() + within
    while not what():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.02)


def _said(root: Path, terminal_id: str) -> str:
    return terminals.listen(root, terminal_id, 0).content.decode(errors="replace")


def _open(root: Path, helper: Helper) -> str:
    opening = terminals.ask(root, "ada", SIZE)
    helper._open_terminals()
    _until(lambda: terminals.find(root, opening.id))
    return opening.id


def test_a_shell_hears_what_is_typed_and_ends_with_exit(root: Path, helper: Helper) -> None:
    one = _open(root, helper)
    terminals.tell(root, one, typed="echo $((40+2)) $(pwd); stty size\n")
    _until(lambda: f"42 {root}" in _said(root, one) and "20 90" in _said(root, one))
    terminals.tell(root, one, size={"columns": 70, "rows": 11})
    terminals.tell(root, one, typed="stty size\n")
    _until(lambda: "11 70" in _said(root, one))
    time.sleep(terminal_process._TOO_SHORT)
    terminals.tell(root, one, typed="exit\n")
    _until(lambda: not terminals.find(root, one).is_open)
    ended = terminals.find(root, one)
    assert ended.ended_at and (ended.asked_by, ended.said) == ("ada", None)
    # What was said can still be read, until the next start of the helper tidies up.
    assert "42" in _said(root, one)
    terminals.tidy(root)
    assert _said(root, one) == "" and not list((root / terminals.ASKED).iterdir())
    assert terminals.find(root, one)


@pytest.mark.parametrize("how", ["closed", "turned off"])
def test_ending_it_ends_what_runs_in_it(root: Path, helper: Helper, how: str) -> None:
    one = _open(root, helper)
    terminals.tell(root, one, typed="echo pid=$$; exec sleep 300\n")
    _until(lambda: "pid=" in _said(root, one).replace("pid=$$", ""))
    shell = int(_said(root, one).replace("pid=$$", "").split("pid=")[1].split()[0])
    if how == "closed":
        terminals.tell(root, one, close=True)
    else:
        (root / "phlo.yaml").write_text("name: shop\n")
    _until(lambda: terminals.find(root, one).ended_at)
    said = None if how == "closed" else "Terminals were turned off."
    assert terminals.find(root, one).said == said
    with pytest.raises(ProcessLookupError):
        os.kill(shell, 0)


def test_one_that_nobody_looks_at_ends(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminals, "ALONE_FOR", timedelta(seconds=0.2))
    opening = terminals.ask(root, "ada", SIZE)
    (root / terminals.SAID).mkdir(parents=True)
    terminal_process._Session(root, opening).run()
    assert "Nobody looked" in (terminals.find(root, opening.id).said or "")


@pytest.mark.parametrize(
    "text", ["name: shop\n", "terminal: {enabled: 'true'}\n", "terminal: true\n", "a: [\n"]
)
def test_only_true_in_the_file_turns_them_on(root: Path, text: str) -> None:
    (root / "phlo.yaml").write_text(text)
    opening = terminals.ask(root, "ada", SIZE)
    Helper(root)._open_terminals()
    assert not terminals.are_on(root)
    assert terminals.find(root, opening.id) is None
    assert not list((root / terminals.ASKED).iterdir())


def test_a_long_story_keeps_its_end(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminals, "PART_BYTES", 10)
    monkeypatch.setattr(terminals, "KEPT_PARTS", 2)
    (root / terminals.SAID).mkdir(parents=True)
    said = terminal_process._Said(root, "a" * 32)
    said.add(b"0123456789abcdefghijKLMNO")
    said.close()
    assert terminals.said_so_far(root, "a" * 32) == 25
    heard = terminals.listen(root, "a" * 32, 0)
    assert (heard.start, heard.content, heard.end) == (10, b"abcdefghij", 20)
    assert terminals.listen(root, "a" * 32, 20).content == b"KLMNO"
    assert terminals.listen(root, "a" * 32, 22).content == b"MNO"
    assert terminals.listen(root, "a" * 32, 25).content == b""


def test_a_link_in_the_shared_folder_is_not_followed(root: Path) -> None:
    """The API's container can write to that folder, and must not reach files outside it."""
    opening = terminals.ask(root, "ada", SIZE)
    typed = root / terminals.ASKED / f"{opening.id}.typed"
    typed.unlink()
    typed.symlink_to(root / "phlo.yaml")
    with pytest.raises(OSError):
        terminal_process._Typed(root, opening.id)
    with pytest.raises(OSError):
        terminals.tell(root, opening.id, typed="x")


def test_one_whose_process_was_cut_off_is_not_open(root: Path) -> None:
    before = datetime.now(UTC) - timedelta(minutes=1)
    one = terminals.Terminal(id="b" * 32, asked_by="ada", opened_at=before, seen_at=before)
    terminals.keep(root, one)
    assert not one.is_open
    old = one.model_copy(update={"id": "c" * 32, "opened_at": before - timedelta(days=60)})
    terminals.keep(root, old)
    terminals.tidy(root)
    assert [found.id for found in terminals.everything(root)] == [one.id]
    assert store.RECORDS in terminals.SAID.parents
