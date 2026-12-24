"""The words that browser scripts wait for are still on Observatory's pages.

The scripts themselves need built images and run at night, so without this a page that
is worded differently breaks them after it has merged.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "packages/phlo-observatory/src/phlo_observatory/src"
SCRIPTS = [
    path for path in sorted((ROOT / "scripts").glob("*.py")) if "agent-browser" in path.read_text()
]
# An accessible name or title in a selector, and the text or name of a step.
WORDS = re.compile(r"""(?:aria-label|title)\^?=\\?"([^"\\]+)|"--(?:text|name)",\s*"([^"]+)\"""")


# Where each one is shown. Common words such as "Run" are on many pages, so finding one
# anywhere would not say that the page the script opens still has it.
SHOWN_BY = {
    "Home": "components/phlo/nav-items.tsx",
    "Older": "routes/_app/branches.tsx",
    "How it ended": "routes/_app/reports.tsx",
    "Only reads": "components/query/answer.tsx",
    "Query results": "components/query/result-views.tsx",
    "Run": "components/query/query-header.tsx",
    "The report could not be read": "routes/_app/reports.tsx",
    "What changed": "routes/_app/branches.tsx",
}


def words_waited_for(source: str) -> set[str]:
    """Return them without a value that the page fills in, as in ``Outcome: success``."""
    return {(one or other).partition(": ")[0] for one, other in WORDS.findall(source)}


def shows(word: str, page: str) -> bool:
    """Return whether a page has a word as text or as a quoted value, not in a comment."""
    text = re.compile(rf"""(?:['"`>]|^)\s*{re.escape(word)}(?!\w)""", re.MULTILINE)
    return bool(
        text.search(re.sub(r"/\*.*?\*/|^\s*//[^\n]*", "", page, flags=re.DOTALL | re.MULTILINE))
    )


def test_every_word_has_its_page() -> None:
    waited_for = set().union(*(words_waited_for(path.read_text()) for path in SCRIPTS))
    assert waited_for == set(SHOWN_BY)


@pytest.mark.parametrize("word", SHOWN_BY)
def test_the_page_shows_the_word_that_scripts_wait_for(word: str) -> None:
    page = (PAGES / SHOWN_BY[word]).read_text(encoding="utf-8")
    assert shows(word, page), f"{SHOWN_BY[word]} does not show {word!r}, which a script waits for"


def test_a_comment_or_a_longer_word_is_not_shown() -> None:
    assert shows("Older", "<Link>\n  Older\n</Link>")
    assert shows("Older", "// The link\n<b>Older</b>")
    assert not shows("Older", "// Older\n/* Older */ const label = 'Olders'")


def test_words_are_found_in_every_kind_of_step() -> None:
    source = """
        _browser(session, "wait", '[aria-label="Rows"] tr')
        "document.querySelector('[title^=\\"Only reads\\"]')"
        _browser(session, "wait", "--text", "Outcome: success")
        _browser(session, "find", "role", "link", "click", "--name", "Older", "--exact")
    """
    assert words_waited_for(source) == {"Rows", "Only reads", "Outcome", "Older"}
