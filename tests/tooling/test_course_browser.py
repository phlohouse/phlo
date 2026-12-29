"""The course's browser check must call a page broken when a reader would."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "course_browser", ROOT / "scripts" / "course_browser.py"
)
assert _SPEC and _SPEC.loader
course_browser = importlib.util.module_from_spec(_SPEC)
sys.modules["course_browser"] = course_browser  # Its dataclass looks itself up there.
_SPEC.loader.exec_module(course_browser)

FINE = {
    "address": "/query",
    "text": "Query",
    "alerts": [],
    "unread": [],
    "problem": False,
    "failed": [],
}


def _judged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, errors: list[str], **page: object
) -> list[str]:
    browser = course_browser.Browser("http://localhost:3001", tmp_path)
    monkeypatch.setattr(browser, "do", lambda *_: {"errors": errors})
    browser.judge("/query", FINE | page)
    return browser.problems


@pytest.mark.parametrize(
    ("page", "said"),
    [
        ({"alerts": ["Couldn't load this page"]}, "Couldn't load this page"),
        ({"unread": ["The DuckDB lakehouse could not be opened."]}, "could not be opened"),
        ({"failed": ["500 from /_build/query.js"]}, "got 500 from /_build/query.js"),
        ({"problem": True}, "could not be shown"),
        ({"stuck": True}, "was not ready"),
        ({"text": "This stack has no Trino SQL endpoint"}, "names Trino"),
    ],
)
def test_a_broken_page_is_a_problem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, page: dict[str, object], said: str
) -> None:
    problems = _judged(monkeypatch, tmp_path, [], **page)
    assert len(problems) == 1 and said in problems[0]


def test_a_tool_may_say_that_it_needs_containers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    said = {"alerts": ["This needs Docker or Podman on the lakehouse's computer."]}
    assert _judged(monkeypatch, tmp_path, [], address="/tools", **said) == []
    assert len(_judged(monkeypatch, tmp_path, [], address="/query", **said)) == 1


def test_a_part_that_could_not_be_read_is_looked_for() -> None:
    """An error in one part of a page has no alert, only this mark or a button."""
    ui = ROOT / "packages/phlo-observatory/src/phlo_observatory/src/components"
    assert "[data-check=unread]" in course_browser.LOOK
    assert "[data-check=check-again]" in course_browser.LOOK
    for part in ("ui/ready.tsx", "phlo/states.tsx"):
        assert 'data-check="unread"' in (ui / part).read_text(encoding="utf-8")


def test_the_page_of_an_exported_file_is_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    browser = course_browser.Browser("http://localhost:3001", tmp_path)
    monkeypatch.setattr(browser, "do", lambda *_: {})
    monkeypatch.setattr(browser, "settled", lambda: FINE)
    monkeypatch.setattr(browser, "every_page", lambda: None)
    monkeypatch.setattr(browser, "ask_a_question", lambda: None)
    monkeypatch.setattr(browser, "open", lambda address: opened.append(address))
    opened: list[str] = []

    monkeypatch.setattr(browser, "ask", lambda _: "/assets/daily_sales_file")
    browser.use()
    assert browser.exported_file == "/assets/daily_sales_file" and browser.exported_file in opened

    monkeypatch.setattr(browser, "ask", lambda _: None)
    browser.use()
    assert browser.exported_file is None


def test_what_broke_in_the_page_is_a_problem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert _judged(monkeypatch, tmp_path, ["x is not a function"]) == [
        "/query broke: x is not a function"
    ]


def test_a_page_that_works_is_not(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert _judged(monkeypatch, tmp_path, []) == []
    # Tools lists what someone could add, so it may name them.
    assert _judged(monkeypatch, tmp_path, [], address="/tools", text="Trino") == []


def test_a_browser_that_answers_nonsense_is_an_error_the_course_reports(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    browser = course_browser.Browser("http://localhost:3001", tmp_path)
    monkeypatch.setattr(
        course_browser.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout="Killed")
    )
    with pytest.raises(RuntimeError, match="Killed"):
        browser.do("open", "/")


def test_a_browser_that_is_not_up_yet_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    down = '{"success": false, "error": "Failed to connect: No such file or directory"}'
    broken = '{"success": false, "error": "net::ERR_ABORTED"}'
    answers = [down, down, '{"success": true, "data": {"result": 1}}', broken]
    monkeypatch.setattr(
        course_browser.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=answers.pop(0))
    )
    monkeypatch.setattr(course_browser, "time", SimpleNamespace(sleep=lambda _seconds: None))
    browser = course_browser.Browser("http://localhost:3001", tmp_path)
    assert browser.do("open", "/") == {"result": 1}
    with pytest.raises(RuntimeError, match="ERR_ABORTED"):
        browser.do("open", "/")
    answers.extend([down] * 4)
    with pytest.raises(RuntimeError, match="Failed to connect"):
        browser.do("open", "/")
