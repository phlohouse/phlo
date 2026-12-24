"""The Learn course and ``examples/online-shop`` must describe the same project.

A reader copies the code from the pages, chapter by chapter. This follows the
same instructions and compares the outcome with the finished example.
"""

from __future__ import annotations

import ast
import json
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from phlo.orchestrators.partition_keys import last_daily_partition_key

ROOT = Path(__file__).resolve().parents[2]
COURSE = ROOT / "docs" / "learn"
EXAMPLE = ROOT / "examples" / "online-shop"
SHOP = ROOT / "src" / "phlo" / "cli" / "templates" / "online_shop" / "shop.py"
# "Create `a.py`:", "Add to `a.py`:", "Change `name` in `a.py` to:", "Replace the top of
# `a.py` with:", "Add to each load in `a.py`:" and, for a command that does it, "It adds to
# `a.py`:", then a code block.
STEP = re.compile(
    r"(?P<verb>Create|Add to each load in|Add to|It adds to|Change|Replace the top of)"
    r"(?: `(?P<name>\w+)` in)? `(?P<path>[\w./-]+)`(?: to| with)?:\n\n"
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


def _replace_top(source: str, code: str) -> str:
    """Put ``code`` in the place of everything above the first class."""
    return code + "\n\n\n" + source[source.index("class ") :]


def apply_step(step: re.Match[str], source: str | None) -> str:
    """Return a file after doing what one step of the course says."""
    code = step["code"]
    if step["verb"] == "Create":
        assert source is None, f"the course creates {step['path']} twice"
        return code + "\n"
    if step["verb"] in {"Add to", "It adds to"}:
        return f"{source.rstrip()}\n\n\n{code}\n" if source else code + "\n"
    assert source is not None, f"the course changes {step['path']} before it creates it"
    if step["verb"] == "Replace the top of":
        return _replace_top(source, code)
    if step["verb"] == "Add to each load in":
        return re.sub(r"^\)\ndef ", f"    {code}\n)\ndef ", source, flags=re.MULTILINE)
    return _replace_definition(source, step["name"], code) if step["name"] else code + "\n"


def _follow_the_course() -> dict[str, str]:
    """Return the project's files after doing what each chapter says."""
    files: dict[str, str] = {}
    for page in json.loads((COURSE / "meta.json").read_text(encoding="utf-8"))["pages"]:
        for step in STEP.finditer((COURSE / f"{page}.md").read_text(encoding="utf-8")):
            files[step["path"]] = apply_step(step, files.get(step["path"]))
    return files


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def test_course_builds_the_finished_example() -> None:
    files = _follow_the_course()
    assert len(files) >= 8, f"only found steps for {sorted(files)}"
    # `phlo init` writes the first lines of phlo.toml, and the course adds to them.
    settings = _lines((EXAMPLE / "phlo.toml").read_text(encoding="utf-8"))
    added = _lines(files.pop("phlo.toml"))
    assert settings[-len(added) :] == added
    for path, content in files.items():
        assert _lines(content) == _lines((EXAMPLE / path).read_text(encoding="utf-8")), path


def test_shop_trades_and_breaks_the_same_way_every_time(tmp_path: Path) -> None:
    # The shop keeps its data next to itself.
    program = shutil.copy(SHOP, tmp_path)

    def shop(*arguments: str) -> str:
        return subprocess.run(
            [sys.executable, program, *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert "12 customers, 8 products" in shop("open")
    # The numbers and names that the pages show.
    shop("trade", "2025-03-03", "2025-03-09")
    first_file = (tmp_path / "source" / "payments" / "2025-03-03.csv").read_text(encoding="utf-8")
    first_rows = "\n".join(first_file.splitlines()[:4])
    assert first_rows in (COURSE / "load-the-shop.md").read_text(encoding="utf-8")
    second_week = shop("trade", "2025-03-10", "2025-03-16")
    assert second_week in (COURSE / "turn-it-into-answers.md").read_text(encoding="utf-8")
    shop("trade", "2025-03-17", "2025-03-20")
    assert "7501-1" in shop("trouble", "bad-item", "2025-03-17")
    shop("trouble", "missing-payments", "2025-03-17")
    assert shop("repair") == "Repaired 1 items, and 1 payment files arrived.\n"
    shop("trouble", "sent-twice", "2025-03-18")
    assert "order 7799 arrived" in shop("trouble", "late-order", "2025-03-19")
    assert "channel" in shop("trouble", "new-column", "2025-03-20")


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Pacific/Pago_Pago"])
def test_shop_and_phlo_mean_the_same_yesterday(
    zone: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # These two are 25 hours apart, so at any moment at least one is not on UTC's day.
    (tmp_path / "phlo.yaml").write_text(f"name: shop\ntimezone: {zone}\n", encoding="utf-8")
    program = shutil.copy(SHOP, tmp_path)
    monkeypatch.chdir(tmp_path)
    yesterday = runpy.run_path(str(program))["_day"]("yesterday")
    assert yesterday.isoformat() == last_daily_partition_key()
