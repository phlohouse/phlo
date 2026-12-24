"""Links phlo prints point at published pages that exist (#1539)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from phlo.docs_links import docs_url
from phlo.exceptions import PhloErrorCode

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def _docs_url_pages() -> list[tuple[str, str]]:
    """Every literal page passed to docs_url() in phlo and its packages."""
    found = []
    for path in [*ROOT.joinpath("src").rglob("*.py"), *ROOT.glob("packages/*/src/**/*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "docs_url"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                found.append((str(path.relative_to(ROOT)), node.args[0].value))
    return found


def test_docs_url_links_the_published_site() -> None:
    assert docs_url("guides/secure-the-stack") == (
        "https://phlohouse.com/docs/guides/secure-the-stack"
    )
    assert docs_url("guides/troubleshoot-errors.md", "phlo-002").endswith(
        "/docs/guides/troubleshoot-errors#phlo-002"
    )


@pytest.mark.parametrize(("where", "page"), _docs_url_pages())
def test_every_linked_page_exists(where: str, page: str) -> None:
    assert (DOCS / f"{page}.md").is_file(), f"{where} links docs/{page}.md, which does not exist"


def test_every_error_code_has_a_troubleshooting_section() -> None:
    guide = (DOCS / "guides/troubleshoot-errors.md").read_text(encoding="utf-8")
    missing = [code.value for code in PhloErrorCode if f"## {code.value}\n" not in guide]
    assert not missing, f"docs/guides/troubleshoot-errors.md has no section for {missing}"


def test_the_first_line_of_a_module_can_describe_its_reference_page() -> None:
    """It goes unquoted into the page's YAML, where a leading backtick stops the docs build."""
    wrong = [
        str(path.relative_to(ROOT))
        for path in ROOT.joinpath("src").rglob("*.py")
        if (text := ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))))
        and (first := text.splitlines()[0]).startswith("`")
        # With a colon in it, the line is quoted.
        and ": " not in first
    ]
    assert not wrong, f"start the docstring of {', '.join(wrong)} with a word"
