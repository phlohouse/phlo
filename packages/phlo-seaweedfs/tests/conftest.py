"""Shared data for the live tests that keep a DuckLake in SeaweedFS."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

ROWS = 20_000


@pytest.fixture(scope="session")
def fill_events() -> Callable[[Path], int]:
    """Replace the template's few events with enough rows to be written as files.

    DuckLake keeps a handful of rows in its catalogue and never touches the store.
    """

    def fill(project_directory: Path) -> int:
        rows = "".join(f"{index},event {index},{index % 97}\n" for index in range(ROWS))
        (project_directory / "data" / "events.csv").write_text(
            f"id,name,value\n{rows}", encoding="utf-8"
        )
        return ROWS

    return fill
