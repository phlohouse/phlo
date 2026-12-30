"""Where a load keeps its files before the table store takes them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.env import use_project_root

from phlo_dlt.dlt_helpers import setup_dlt_pipeline

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_projects_with_the_same_table_never_share_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two projects on one machine, both named shop, both loading events for a day."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "temporary"))
    (tmp_path / "temporary").mkdir()
    folders = []
    for parent in ("one", "two", "one"):
        project = tmp_path / parent / "shop"
        project.mkdir(parents=True, exist_ok=True)
        with use_project_root(project):
            folders.append(setup_dlt_pipeline("events_2026_01_01", "events_2026_01_01")[1])
    first, second, again = folders
    assert first != second and first == again  # A retry finds what its load left.
    assert first.is_relative_to(tmp_path / "temporary")


def test_other_users_cannot_read_what_is_being_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    setup_dlt_pipeline("events", "events")
    (owner,) = tmp_path.glob("phlo*")
    assert owner.stat().st_mode & 0o077 == 0
