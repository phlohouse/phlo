"""``phlo init --force`` in a folder with files, and in one with an unusual name."""

from __future__ import annotations

import re
import tomllib
from importlib import metadata
from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner
from hypothesis import given
from hypothesis import strategies as st

from phlo.cli.main import cli
from phlo.cli.templates.builtin import package_name
from phlo.cli.templates.existing import put_project

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("installed_once")


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }


def test_what_someone_wrote_in_the_folder_is_not_lost(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "README.md").write_text("# Mine\n")
    (tmp_path / ".gitignore").write_text("mine/\n.venv/")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "mine"\n')
    (tmp_path / "pyproject.toml.bak").write_text("older")
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains" / "__init__.py").write_text("MINE = 1\n")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["init", ".", "--force", "--stack", "puddle"])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "README.md").read_text() == "# Mine\n"
    assert (tmp_path / "domains" / "__init__.py").read_text() == "MINE = 1\n"
    ignored = (tmp_path / ".gitignore").read_text().splitlines()
    assert ignored[:3] == ["mine/", ".venv/", ".env"] and ignored.count(".venv/") == 1
    assert "phlo[" in (tmp_path / "pyproject.toml").read_text()
    assert (tmp_path / "pyproject.toml.bak2").read_text() == '[project]\nname = "mine"\n'
    assert (tmp_path / "pyproject.toml.bak").read_text() == "older"
    assert "pyproject.toml: yours is now pyproject.toml.bak2" in result.output


def test_a_folder_stays_as_it_was_when_a_file_cannot_be_written(
    tmp_path: Path, monkeypatch
) -> None:
    made, project = tmp_path / "made", tmp_path / "project"
    (made / "new" / "deep").mkdir(parents=True)
    for name in ("a.txt", "new/deep/b.txt", "z.txt"):
        (made / name).write_text("phlo's")
    project.mkdir()
    (project / "a.txt").write_text("mine")
    (project / "z.txt").mkdir()

    with pytest.raises(OSError):
        put_project(made, project)

    assert _files(project) == {"a.txt": b"mine"}
    assert sorted(path.name for path in project.iterdir()) == ["a.txt", "z.txt"]


@pytest.mark.parametrize(
    ("folder", "package"),
    [
        ("shop", "shop"),
        ("my_shop", "my_shop"),
        ("My Shop", "my-shop"),
        ("café", "cafe"),
        ("\u65e5\u672c", "phlo-project"),
        ("_", "phlo-project"),
        ("phlo", "phlo-project"),
        ("Pydantic", "Pydantic-project"),
    ],
)
def test_the_package_has_a_name_that_uv_accepts(folder: str, package: str) -> None:
    assert package_name(folder) == package


@pytest.mark.parametrize("name", ["123", "yes", "café", 'a"b', "My Shop"])
def test_the_project_is_called_as_its_folder(tmp_path: Path, monkeypatch, name: str) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["init", name, "--stack", "puddle"])
    assert result.exit_code == 0, result.output
    assert yaml.safe_load((tmp_path / name / "phlo.yaml").read_text("utf-8"))["name"] == name
    tomllib.loads((tmp_path / name / "pyproject.toml").read_text("utf-8"))
    assert "dbt" not in (tmp_path / name / "README.md").read_text("utf-8")


def test_package_name_does_not_scan_all_distributions(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_scan() -> object:
        raise AssertionError("package_name should not enumerate every installed distribution")

    monkeypatch.setattr(metadata, "distributions", fail_scan)
    assert package_name("shop") == "shop"
    assert package_name("Pydantic") == "Pydantic-project"
    assert package_name("phlo_api") == "phlo_api-project"
    assert package_name("phlo") == "phlo-project"


@given(folder=st.text(min_size=0, max_size=40))
def test_package_name_always_produces_valid_pep508_name(folder: str) -> None:
    result = package_name(folder)
    assert re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?", result)
    assert re.sub(r"[-_.]+", "-", result.lower()) != "phlo"
