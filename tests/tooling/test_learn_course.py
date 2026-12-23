"""The Learn course and ``examples/online-shop`` must describe the same project.

A reader copies the code from the pages, chapter by chapter. This follows the
same instructions and compares the outcome with the finished example.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COURSE = ROOT / "docs" / "learn"
EXAMPLE = ROOT / "examples" / "online-shop"
# "Create `a.py`:", "Add to `a.py`:" and "Change `name` in `a.py` to:", then a code block.
STEP = re.compile(
    r"(?P<verb>Create|Add to|Change)(?: `(?P<name>\w+)` in)? `(?P<path>[\w./-]+)`(?: to)?:\n\n"
    r"```\w+\n(?P<code>.*?)\n```",
    re.DOTALL,
)


def _replace_definition(source: str, name: str, code: str) -> str:
    """Put ``code`` in the place of the function or class called ``name``."""
    found = [node for node in ast.parse(source).body if getattr(node, "name", None) == name]
    assert len(found) == 1, f"the course changes {name}, which it has not created"
    node = found[0]
    first = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    lines = source.splitlines()
    return "\n".join([*lines[: first - 1], code, *lines[node.end_lineno :]])


def _follow_the_course() -> dict[str, str]:
    """Return the project's files after doing what each chapter says."""
    files: dict[str, str] = {}
    for page in json.loads((COURSE / "meta.json").read_text(encoding="utf-8"))["pages"]:
        for step in STEP.finditer((COURSE / f"{page}.md").read_text(encoding="utf-8")):
            path, code = step["path"], step["code"]
            if step["name"]:
                files[path] = _replace_definition(files[path], step["name"], code)
            elif step["verb"] == "Add to":
                files[path] = f"{files.get(path, '')}\n{code}"
            else:
                files[path] = code
    return files


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def test_course_builds_the_finished_example() -> None:
    files = _follow_the_course()
    assert len(files) >= 9, f"only found steps for {sorted(files)}"
    # `phlo init` writes the first lines of phlo.toml, and the course adds to them.
    settings = _lines((EXAMPLE / "phlo.toml").read_text(encoding="utf-8"))
    added = _lines(files.pop("phlo.toml"))
    assert settings[-len(added) :] == added
    for path, content in files.items():
        assert _lines(content) == _lines((EXAMPLE / path).read_text(encoding="utf-8")), path


def test_shop_trades_and_breaks_the_same_way_every_time(tmp_path: Path) -> None:
    # The shop keeps its data next to itself.
    program = shutil.copy(EXAMPLE / "shop.py", tmp_path)

    def shop(*arguments: str) -> str:
        return subprocess.run(
            [sys.executable, program, *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert "12 customers, 8 products" in shop("open")
    # The numbers and names that the pages show.
    first_week = shop("trade", "2025-03-03", "2025-03-09")
    assert first_week in (COURSE / "load-the-shop.md").read_text(encoding="utf-8")
    shop("trade", "2025-03-10", "2025-03-20")
    assert "7501-1" in shop("trouble", "bad-item", "2025-03-17")
    shop("trouble", "missing-payments", "2025-03-17")
    assert shop("repair") == "Repaired 1 items, and 1 payment files arrived.\n"
    shop("trouble", "sent-twice", "2025-03-18")
    assert "order 7799 arrived" in shop("trouble", "late-order", "2025-03-19")
    assert "channel" in shop("trouble", "new-column", "2025-03-20")
