"""Development containers install the workspace packages behind each phlo-api extra."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from phlo_api.dev_workspace import main, plan

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_provider_extras_map_to_their_workspace_packages() -> None:
    packages, api_extras = plan(ROOT, ["dagster", "minio", "trino"])
    assert packages == ["phlo-dagster", "phlo-minio", "phlo-trino"]
    assert api_extras == []


def test_workspace_dependencies_come_first() -> None:
    # The ClickStack provider needs the unreleased exporter from the workspace.
    packages, _ = plan(ROOT, ["clickstack"])
    assert packages == ["phlo-otel", "phlo-clickstack"]


def test_an_extra_of_third_party_packages_stays_a_phlo_api_extra() -> None:
    packages, api_extras = plan(ROOT, ["notebooks"])
    assert packages == []
    assert api_extras == ["notebooks"]


def test_every_published_extra_is_installable() -> None:
    import tomllib

    project = tomllib.loads((ROOT / "packages/phlo-api/pyproject.toml").read_text())["project"]
    extras = [name for name in project["optional-dependencies"] if name != "dev"]
    packages, _ = plan(ROOT, extras)
    assert all((ROOT / "packages" / name / "pyproject.toml").is_file() for name in packages)


def test_an_unpublished_extra_fails(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["dev_workspace.py", str(ROOT), "trino,bogus"]) == 1
    assert "bogus" in capsys.readouterr().err
