"""Notebook model promotion belongs to the project's transformation provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo.capabilities import model_promotion
from phlo.capabilities.model_promotion import (
    active_model_promotion,
)


class _Promotion:
    label = "x"
    notes = ""

    def plan(self, project, **kwargs):
        return []


def _providers(monkeypatch: pytest.MonkeyPatch, **found) -> None:
    monkeypatch.setattr(model_promotion, "_promotions", lambda: found)


def test_the_selected_provider_decides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dbt, other = _Promotion(), _Promotion()
    _providers(monkeypatch, dbt=dbt, other=other)
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER", raising=False)
    # Two providers can take models and none is selected: the project must choose.
    assert active_model_promotion(tmp_path) is None
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "other")
    assert active_model_promotion(tmp_path) is other
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "transform")
    assert active_model_promotion(tmp_path) is None
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER")
    _providers(monkeypatch, dbt=dbt)
    assert active_model_promotion(tmp_path) is dbt


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (None, ".phlo/notebook-git"),
        ("PHLO_NOTEBOOK_GIT_DIR=", ".phlo/notebook-git"),
        ("PHLO_NOTEBOOK_GIT_DIR=.git", ".git"),
    ],
)
def test_only_the_projects_git_directory_is_mounted_writable(
    tmp_path: Path, line: str | None, expected: str
) -> None:
    from phlo.config.layout import env_defaults_path
    from phlo.plugins.compose.runtime_dirs import notebook_git_dir, prepare_runtime_directories

    phlo_dir = tmp_path / ".phlo"
    if line is not None:
        path = env_defaults_path(phlo_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{line}\n", encoding="utf-8")
    assert notebook_git_dir(phlo_dir) == expected
    prepare_runtime_directories(phlo_dir, ["phlo-api"])
    assert (tmp_path / ".phlo/notebook-git").is_dir() is (expected != ".git")


def test_another_git_directory_is_refused(tmp_path: Path) -> None:
    from phlo.config.layout import env_defaults_path
    from phlo.plugins.compose.runtime_dirs import notebook_git_dir

    path = env_defaults_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("PHLO_NOTEBOOK_GIT_DIR=../other/.git\n", encoding="utf-8")
    with pytest.raises(ValueError, match="PHLO_NOTEBOOK_GIT_DIR"):
        notebook_git_dir(tmp_path)
