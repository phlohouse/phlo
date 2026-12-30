"""The rows a failed SQL check returned."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
from phlo.failed_rows import failed_rows, rows_text, without_rows
from phlo.semantic import run as semantic_run
from phlo.semantic.run import SemanticEngine

if TYPE_CHECKING:
    from pathlib import Path

ROWS = [{"day": "2025-03-04", "revenue": -5}, {"day": "2025-03-05", "revenue": None}]


class _Engine:
    display_name = "Fake"
    sql_dialect = "duckdb"

    def __init__(self) -> None:
        self.asked: list[tuple[str, int]] = []

    def validate(self, sql: str, scope: str) -> str:
        return sql

    async def run(self, sql: str, *, limit: int, **_: Any) -> dict[str, Any]:
        self.asked.append((sql, limit))
        return {
            "columns": [{"name": "day", "type": "date"}, {"name": "revenue", "type": "int"}],
            "rows": ROWS,
            "has_more": False,
        }


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> _Engine:
    fake = _Engine()
    monkeypatch.setattr(
        semantic_run,
        "resolve_semantic_engine",
        lambda: SemanticEngine(name="fake", engine=fake, scope="lake", env="dev"),  # type: ignore[arg-type]  # reason: only what the read uses
    )
    return fake


def test_a_few_rows_are_read_through_the_read_only_path(tmp_path: Path, engine: _Engine) -> None:
    assert failed_rows("select * from t", tmp_path, limit=2) == ROWS
    assert engine.asked == [("select * from t", 2)]


def test_they_can_be_read_from_inside_an_event_loop(tmp_path: Path, engine: _Engine) -> None:
    async def check() -> list[dict[str, Any]]:
        return failed_rows("select * from t", tmp_path)

    assert asyncio.run(check()) == ROWS


def test_a_failure_without_a_reader_keeps_its_own_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nobody() -> SemanticEngine:
        raise ReadOnlyQueryUnavailable("no engine")

    monkeypatch.setattr(semantic_run, "resolve_semantic_engine", nobody)
    assert failed_rows("select 1", tmp_path) == []
    assert failed_rows(None, tmp_path) == []
    assert rows_text("a", []) == ""


def test_rows_stand_on_their_own_lines_and_come_out_again() -> None:
    message = "no_refunds failed (test returned 7 row(s)); other failed (test returned 1 row(s))"
    text = message + rows_text("no_refunds", ROWS, 7) + rows_text("other", [{"note": "a\nb"}], 1)

    assert text.splitlines()[1:] == [
        "Rows that failed no_refunds (first 2 of 7):",
        "  day=2025-03-04, revenue=-5",
        "  day=2025-03-05, revenue=null",
        "Rows that failed other:",
        "  note=a b",
    ]
    assert without_rows(text) == message
    assert without_rows(text + "\nRun it again.") == message + "\nRun it again."
