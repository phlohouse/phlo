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


def words_waited_for(source: str) -> set[str]:
    """Return them without a value that the page fills in, as in ``Outcome: success``."""
    return {(one or other).partition(": ")[0] for one, other in WORDS.findall(source)}


@pytest.fixture(scope="module")
def pages() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(PAGES.rglob("*.tsx"))
        if ".test." not in path.name
    )


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.stem)
def test_browser_scripts_wait_for_words_that_pages_have(script: Path, pages: str) -> None:
    missing = {word for word in words_waited_for(script.read_text()) if word not in pages}
    assert not missing, f"{script.name} waits for words that no page has: {sorted(missing)}"


def test_words_are_found_in_every_kind_of_step() -> None:
    source = """
        _browser(session, "wait", '[aria-label="Rows"] tr')
        "document.querySelector('[title^=\\"Only reads\\"]')"
        _browser(session, "wait", "--text", "Outcome: success")
        _browser(session, "find", "role", "link", "click", "--name", "Older", "--exact")
    """
    assert words_waited_for(source) == {"Rows", "Only reads", "Outcome", "Older"}
