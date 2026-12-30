"""A project with one model and a change to it."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.changes import model_files, records
from phlo.changes.records import Change, ChangedFile

if TYPE_CHECKING:
    from pathlib import Path

MODEL = "dbt/models/silver/orders.sql"
BEFORE = "select 1 as id\n"
AFTER = "select 2 as id\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The project. Its models are in the folder of the path above."""
    file = tmp_path / MODEL
    file.parent.mkdir(parents=True)
    file.write_text(BEFORE)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / ".phlo").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        model_files,
        "model_folders",
        lambda root: [(root / "dbt/models").resolve()],
    )
    return tmp_path


def a_change(root: Path, *files: ChangedFile, by: str = "ann") -> Change:
    """Keep a change to the model, or to ``files``."""
    now = records.now()
    change = Change(
        id=records.new_id(root, "orders"),
        model="orders",
        note="Count refunds too",
        by=by,
        created_at=now,
        updated_at=now,
        files=list(files) or [ChangedFile(path=MODEL, before=BEFORE, content=AFTER)],
    )
    records.write(root, change)
    return change
