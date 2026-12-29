"""The Learn course and ``examples/online-shop`` must describe the same project.

A reader copies the code from the pages, chapter by chapter. This follows the
same instructions and compares the outcome with the finished example.
"""

from __future__ import annotations

import importlib.util
import json
import runpy
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from phlo.orchestrators.partition_keys import last_daily_partition_key

ROOT = Path(__file__).resolve().parents[2]
COURSE = ROOT / "docs" / "learn"
EXAMPLE = ROOT / "examples" / "online-shop"
SHOP = ROOT / "src" / "phlo" / "cli" / "templates" / "online_shop" / "shop.py"
_SPEC = importlib.util.spec_from_file_location("run_course", ROOT / "scripts" / "run_course.py")
assert _SPEC and _SPEC.loader
run_course = importlib.util.module_from_spec(_SPEC)
sys.modules["run_course"] = run_course  # Its dataclass looks itself up there.
_SPEC.loader.exec_module(run_course)


def _follow_the_course() -> dict[str, str]:
    """Return the project's files after doing what each chapter says."""
    files: dict[str, str] = {}
    for page in json.loads((COURSE / "meta.json").read_text(encoding="utf-8"))["pages"]:
        for step in run_course.STEP.finditer((COURSE / f"{page}.md").read_text(encoding="utf-8")):
            files[step["path"]] = run_course.apply_step(step, files.get(step["path"]))
    return files


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def test_course_builds_the_finished_example() -> None:
    files = _follow_the_course()
    assert len(files) >= 8, f"only found steps for {sorted(files)}"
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


def test_repair_gives_a_bad_item_the_quantity_that_was_paid_for(tmp_path: Path) -> None:
    program = shutil.copy(SHOP, tmp_path)

    def shop(*arguments: str) -> None:
        subprocess.run([sys.executable, program, *arguments], capture_output=True, check=True)

    def quantities() -> dict[str, int]:
        with closing(sqlite3.connect(tmp_path / "source" / "shop.db")) as database:
            return dict(database.execute("select item_id, quantity from order_items"))

    shop("open")
    shop("trade", "2025-03-10", "2025-03-17")
    before = quantities()
    assert before["7501-1"] > 1
    shop("trouble", "bad-item", "2025-03-17")
    assert quantities()["7501-1"] < 0
    shop("repair")
    assert quantities() == before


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


def test_the_course_run_finds_every_instruction_it_carries_out() -> None:
    """A page that is worded differently must not silently drop a step from the run."""
    pages = "".join(path.read_text(encoding="utf-8") for path in COURSE.glob("*.md"))
    for words in (
        *run_course.IN_WORDS,
        *run_course.SPECIAL,
        *run_course.ON_OWN_COMPUTER,
        *run_course.NOT_ON_ONE_MACHINE,
        *run_course.OWN_NUMBERS,
    ):
        assert words in pages, words


def test_real_accounts_are_used_only_when_a_person_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    page = (COURSE / f"{run_course.ACCOUNTS_PAGE}.md").read_text(encoding="utf-8")
    accounts = object.__new__(run_course.Accounts)
    assert all(words in page for words in accounts.words(page))
    for name in ("MOTHERDUCK_TEST_TOKEN", "R2_TEST_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="MOTHERDUCK_TEST_TOKEN"):
        run_course.Accounts(None, None)
    workflow = (ROOT / ".github" / "workflows" / "course.yml").read_text(encoding="utf-8")
    called, by_hand = workflow.split("workflow_call:")[1].split("workflow_dispatch:")
    assert "accounts" not in called
    assert "accounts:" in by_hand
    lines = [line for line in workflow.splitlines() if "secrets." in line]
    assert lines
    assert all("inputs.accounts && secrets." in line for line in lines)


def test_the_course_run_compares_output_like_a_person() -> None:
    shown = "Run 3b2b72fd: 3 assets\n  dim_a, dim_b: done\nrows  5"
    assert not run_course.not_shown(shown, "Run 1c2d3e4f: 3 assets\n  dim_b, dim_a: done\nrows\t5")
    assert run_course.not_shown(shown, "Run 1c2d3e4f: 3 assets\n  dim_a, dim_b: done\nrows 6") == [
        "rows  5"
    ]
    assert not run_course.not_shown("rows  5", "rows 6", roughly=True)
