"""Show the rows a failed SQL check returned.

A SQL check fails by returning the rows that break its rule. The engine that ran
it reports only how many there were, so this reads a few of them again through
the query engine's read-only path. Access policies, masks and budgets therefore
apply as they do on the Query page.

Rows are for the person at the project: they stand in the failure's text, on
their own lines, and :func:`without_rows` takes them out before a message leaves
for a destination outside it.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

SHOWN_ROWS = 5
_MAX_VALUE = 60
_HEADING = "Rows that failed "
_BLOCK = re.compile(rf"\n{_HEADING}[^\n]*:(?:\n  [^\n]*)*")


def failed_rows(sql: str | None, root: Path, *, limit: int = SHOWN_ROWS) -> list[dict[str, Any]]:
    """The first rows ``sql`` returns, or none when no engine will read them.

    The check has already failed and said so, so whatever stops this read (no
    engine with a read-only path, a table it may not read, a run whose tables
    are not published yet) only costs the rows.
    """
    if not sql:
        return []
    try:
        # An orchestrator may call this from inside its own event loop.
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, _read(sql, root, limit)).result()
    except Exception as exc:  # noqa: BLE001  # reason: rows are extra; the failure itself is already reported
        logger.info("failed_rows_not_read", reason=str(exc))
        return []


async def _read(sql: str, root: Path, limit: int) -> list[dict[str, Any]]:
    from phlo.semantic.run import resolve_semantic_engine, run_sql

    _statement, answer, _warning = await run_sql(
        sql, resolve_semantic_engine(), root=root, person="phlo", row_limit=limit
    )
    names = [str(column["name"]) for column in answer["columns"]]
    return [
        dict(row) if isinstance(row, Mapping) else dict(zip(names, row, strict=True))
        for row in answer["rows"][:limit]
    ]


def rows_text(check: str, rows: list[dict[str, Any]], total: int | None = None) -> str:
    """``rows`` as lines to add after a failure's own text; empty without rows."""
    if not rows:
        return ""
    first = f" (first {len(rows)} of {total})" if total and total > len(rows) else ""
    lines = [
        "  " + ", ".join(f"{name}={_shown(value)}" for name, value in row.items()) for row in rows
    ]
    return "\n".join([f"\n{_HEADING}{check}{first}:", *lines])


def without_rows(text: str) -> str:
    """``text`` without the rows :func:`rows_text` added to it."""
    return _BLOCK.sub("", text)


def _shown(value: Any) -> str:
    text = "null" if value is None else " ".join(str(value).split())
    return text if len(text) <= _MAX_VALUE else text[: _MAX_VALUE - 1] + "…"
