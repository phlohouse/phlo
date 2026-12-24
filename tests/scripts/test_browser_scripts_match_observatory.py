"""Browser scripts find things by fixed names, which are still on Observatory's pages.

The scripts themselves need built images and run after a merge, so without this a page
that loses a name breaks them there. They never look for what a page says, so that new
wording cannot break them at all.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "packages/phlo-observatory/src/phlo_observatory/src"
SCRIPTS = {
    path.name: path.read_text(encoding="utf-8")
    for path in sorted((ROOT / "scripts").glob("*.py"))
    if "agent-browser" in path.read_text(encoding="utf-8")
}
# In a selector, or given to the helper that builds one.
NAMES = re.compile(r"""data-check=(?:\\?")?([a-z-]+)|_check\(["']([a-z-]+)""")
# An accessible name or title in a selector, and the text or name of a step.
WORDS = re.compile(r"""(?:aria-label|title)\^?=\\?"([^"\\]+)|"--(?:text|name)",\s*"([^"]+)\"""")


def names_looked_for(source: str) -> set[str]:
    return {one or other for one, other in NAMES.findall(source)}


def words_waited_for(source: str) -> set[str]:
    return {one or other for one, other in WORDS.findall(source)}


@pytest.mark.parametrize("script", SCRIPTS)
def test_every_name_a_script_looks_for_is_on_a_page(script: str) -> None:
    pages = [path for path in PAGES.rglob("*.tsx") if ".test." not in path.name]
    shown = {
        name
        for path in pages
        for name in re.findall(r'\s(?:data-)?check="([a-z-]+)"', path.read_text(encoding="utf-8"))
    }
    # A table gets its name through a property, so it must pass that on.
    table = (PAGES / "components/ui/table.tsx").read_text(encoding="utf-8")
    assert "<table\n          aria-label={label}\n          data-check={check}\n" in table
    assert names_looked_for(SCRIPTS[script])
    assert names_looked_for(SCRIPTS[script]) <= shown


@pytest.mark.parametrize("script", SCRIPTS)
def test_no_step_waits_for_what_a_page_says(script: str) -> None:
    assert not words_waited_for(SCRIPTS[script]), "give the element a data-check name instead"


def test_names_and_words_are_found_in_every_kind_of_step() -> None:
    source = """
        _browser(session, "wait", '[data-check="rows"] tr')
        "document.querySelector('[data-check=\\"engine\\"]')"
        here('[data-check=again]')
        _browser(session, "click", _check("older"))
        f"document.querySelector('{_check('outcome')}')"
        _browser(session, "wait", '[aria-label="Rows"] tr')
        "document.querySelector('[title^=\\"Stops at\\"]')"
        _browser(session, "wait", "--text", "Outcome: success")
        _browser(session, "find", "role", "link", "click", "--name", "Older", "--exact")
    """
    assert names_looked_for(source) == {"rows", "engine", "again", "older", "outcome"}
    assert words_waited_for(source) == {"Rows", "Stops at", "Outcome: success", "Older"}
