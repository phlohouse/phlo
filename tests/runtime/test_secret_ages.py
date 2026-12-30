"""phlo remembers when a secret changed, and never what it is."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.secret_ages import RECORD, secret_ages, set_secret_ages

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def phlo_dir(tmp_path: Path) -> Path:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    return phlo_dir


def test_only_what_changed_gets_a_new_time(phlo_dir: Path) -> None:
    store.write_project_secrets(phlo_dir, {"A": "one", "B": "two"}, encrypt=False)
    set_secret_ages(phlo_dir, {"A": "2026-01-01T00:00:00+00:00", "B": "2026-01-01T00:00:00+00:00"})
    store.update_project_secrets(phlo_dir, {"B": "three"})
    ages = secret_ages(phlo_dir)
    assert ages["A"] == "2026-01-01T00:00:00+00:00"
    assert ages["B"] > "2026-01-02"
    assert "three" not in (phlo_dir / RECORD).read_text()


def test_a_removed_or_emptied_secret_has_no_time(phlo_dir: Path) -> None:
    store.write_project_secrets(phlo_dir, {"A": "one", "B": "two"}, encrypt=False)
    store.update_project_secrets(phlo_dir, {"A": None, "B": ""})
    assert secret_ages(phlo_dir) == {}


def test_old_values_kept_during_a_swap_are_not_secrets(phlo_dir: Path) -> None:
    kept = store.ROTATION_PREVIOUS_PREFIX + "A"
    store.write_project_secrets(phlo_dir, {"A": "one", kept: "zero"}, encrypt=False)
    assert set(secret_ages(phlo_dir)) == {"A"}


@pytest.mark.parametrize("text", ["", "[]", '{"A": 3}', "{"])
def test_a_record_that_cannot_be_read_says_nothing(phlo_dir: Path, text: str) -> None:
    (phlo_dir / RECORD).parent.mkdir()
    (phlo_dir / RECORD).write_text(text)
    assert secret_ages(phlo_dir) == {}
