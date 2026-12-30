"""Notebook model promotion belongs to the project's transformation provider."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.capabilities import model_promotion
from phlo.capabilities.model_promotion import (
    active_model_promotion,
)

if TYPE_CHECKING:
    from pathlib import Path


class _Promotion:
    label = "x"
    notes = ""

    def plan(self, project, **kwargs):
        return []


class _Provider:
    """An installed provider; its models are in ``folder``."""

    def __init__(self, name: str, folder: str = "none") -> None:
        self.name, self.folder, self.promotion = name, folder, _Promotion()

    def load(self):
        return lambda: self

    def get_model_promotion(self) -> _Promotion:
        return self.promotion

    def get_model_folders(self, project: Path) -> list[Path]:
        return [project / self.folder]


def _installed(monkeypatch: pytest.MonkeyPatch, *providers: _Provider) -> None:
    monkeypatch.setattr(model_promotion, "entry_points", lambda group: list(providers))
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER", raising=False)


def test_the_selected_provider_decides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dbt, other = _Provider("dbt"), _Provider("other")
    _installed(monkeypatch, dbt, other)
    # Two providers can take models and none is selected: the project must choose.
    assert active_model_promotion(tmp_path) is None
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "other")
    assert active_model_promotion(tmp_path) is other.promotion
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "transform")
    assert active_model_promotion(tmp_path) is None
    _installed(monkeypatch, dbt)
    assert active_model_promotion(tmp_path) is dbt.promotion


def test_the_provider_that_the_project_has_models_of_decides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "models").mkdir()
    dbt, other = _Provider("dbt", "models"), _Provider("other")
    _installed(monkeypatch, dbt, other)
    assert active_model_promotion(tmp_path) is dbt.promotion
    other.folder = "models"
    assert active_model_promotion(tmp_path) is None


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
