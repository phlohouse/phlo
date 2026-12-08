"""The skip-release policy: a release upgrades directly from the two release lines before it."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.version import Version

from phlo.upgrade import paths
from phlo.upgrade.paths import untested_upgrade_path

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("0.19.0", "0.20.0"),
        ("0.18.0", "0.20.0"),
        ("0.18.3", "0.20.1"),
        ("0.20.0", "0.20.4"),
        ("1.2.0", "1.4.0"),
    ],
)
def test_n_minus_one_and_n_minus_two_are_tested(current: str, target: str) -> None:
    assert untested_upgrade_path(current, target) is None


def test_n_minus_three_names_the_release_to_step_through() -> None:
    reason = untested_upgrade_path("0.17.0", "0.20.0")
    assert reason is not None
    assert "3 releases ahead" in reason
    assert "--to '0.19.*'" in reason
    assert "--allow-untested-path" in reason


def test_crossing_a_major_without_a_recorded_path_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(paths, "PREVIOUS_MAJOR_FINAL_LINES", {})
    reason = untested_upgrade_path("0.21.0", "1.0.0")
    assert reason is not None and "no tested upgrade path" in reason


def test_crossing_a_major_follows_the_recorded_final_lines(monkeypatch) -> None:
    monkeypatch.setattr(paths, "PREVIOUS_MAJOR_FINAL_LINES", {1: ((0, 20), (0, 21))})
    assert untested_upgrade_path("0.21.2", "1.0.0") is None
    assert untested_upgrade_path("0.20.0", "1.0.0") is None
    assert untested_upgrade_path("0.21.0", "1.1.0") is None
    assert "Upgrade to 1.0 first" in (untested_upgrade_path("0.20.0", "1.1.0") or "")
    assert "tested upgrading from 0.20" in (untested_upgrade_path("0.19.0", "1.0.0") or "")
    assert "no tested upgrade path" in (untested_upgrade_path("0.21.0", "2.0.0") or "")


def test_a_major_release_records_where_it_is_tested_from() -> None:
    """The release that starts a major must say which earlier lines it upgrades from."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    major = Version(project["project"]["version"]).major
    if major >= 1:
        assert major in paths.PREVIOUS_MAJOR_FINAL_LINES
