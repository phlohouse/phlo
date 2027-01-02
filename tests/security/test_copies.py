"""Which copies outside the lakehouse a later rule has overtaken, and what is said of them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from phlo.security.access_policy import read_access_policies
from phlo.security.copies import FOLDER, Copied, copies, note_copy, overtaken

OPEN = Copied("gold.orders", {"id": None, "Email": None})
HIDES = {"table": "gold.orders", "users": ["ana"], "column_masks": {"email": "NULL"}}


def _said(root: Path, *entries: dict[str, Any], table: str | None = None) -> list[str]:
    return overtaken(read_access_policies({"access_policies": list(entries)}), copies(root), table)


def test_a_copy_is_overtaken_by_a_later_rule_until_it_is_made_again(tmp_path: Path) -> None:
    note_copy(tmp_path, "The export orders", [OPEN], asset="orders", keeps_earlier=True)
    assert overtaken(None, copies(tmp_path)) == []
    (said,) = _said(tmp_path, HIDES)
    assert "before the current rules for Email in gold.orders" in said
    assert "run phlo run orders." in said and "Its earlier files stay" in said

    masked = Copied("gold.orders", {"id": None, "Email": "NULL"})
    note_copy(tmp_path, "The export orders", [masked], asset="orders", keeps_earlier=True)
    assert _said(tmp_path, HIDES) == []


@pytest.mark.parametrize(
    ("entry", "table", "told"),
    [
        ({"row_filter": "id < 5"}, None, True),
        ({"column_masks": {"phone": "NULL"}}, None, False),
        ({"table": "silver.orders", "row_filter": "id < 5"}, None, False),
        ({"row_filter": "id < 5"}, "gold.orders", True),
        ({"row_filter": "id < 5"}, "gold.other", False),
    ],
)
def test_only_what_the_copy_holds_counts(
    tmp_path: Path, entry: dict[str, Any], table: str | None, told: bool
) -> None:
    note_copy(tmp_path, "gold.orders in postgres", [OPEN])
    said = _said(tmp_path, {"table": "gold.orders", "users": ["ana"], **entry}, table=table)
    assert bool(said) is told


def test_a_rule_about_one_catalogue_leaves_copies_from_another(tmp_path: Path) -> None:
    note_copy(tmp_path, "a", [Copied("lake.gold.orders", {"email": None})])
    assert _said(tmp_path, {**HIDES, "catalog": "other"}) == []
    assert len(_said(tmp_path, {**HIDES, "catalog": "lake"})) == 1


@pytest.mark.parametrize(
    ("days", "command"),
    [
        (["2025-01-01"], "phlo run orders --partition 2025-01-01."),
        (["2025-01-01", "2025-01-02"], "phlo run orders --partition 2025-01-01,2025-01-02."),
        (
            [f"2025-01-0{day}" for day in range(1, 6)],
            "phlo run orders --partition-range 2025-01-01..2025-01-05.",
        ),
        (
            ["2025-01-01", "2025-01-02", "2025-01-03", "2025-12-31"],
            "phlo run orders --partition 2025-01-01,2025-01-02,2025-01-03,2025-12-31.",
        ),
        (["a", "b", "c", "d"], "phlo run orders --partition a,b,c,d."),
    ],
)
def test_one_command_makes_every_partition_again(
    tmp_path: Path, days: list[str], command: str
) -> None:
    for day in days:
        note_copy(tmp_path, "The export orders", [OPEN], asset="orders", partition=day)
    (said,) = _said(tmp_path, HIDES)
    assert said.endswith(command)


def test_a_copy_that_leaves_nothing_out_on_purpose_is_named_as_such(tmp_path: Path) -> None:
    note_copy(tmp_path, "gold.orders in postgres", [OPEN], asset="orders", on_purpose=True)
    (said,) = _said(tmp_path, HIDES)
    assert "because its code says so" in said and "phlo run" not in said


@pytest.mark.parametrize("text", ["{", "[]", "null", '{"name": "a"}'])
def test_a_record_that_cannot_be_read_is_not_passed_over(tmp_path: Path, text: str) -> None:
    (tmp_path / FOLDER).mkdir(parents=True)
    (tmp_path / FOLDER / "x.json").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="its copy is unknown"):
        copies(tmp_path)
