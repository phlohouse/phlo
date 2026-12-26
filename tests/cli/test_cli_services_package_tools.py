"""A tool that is only a package is added to the project and taken out again, with no service."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands.services import containerless, package_tools, processes
from phlo.cli.commands.services.add import add_cmd
from phlo.cli.commands.services.change_plan import Part
from phlo.cli.commands.services.remove import remove_cmd
from phlo.cli.commands.services.tools import tools_of
from phlo.plugins import project_install

_PYPROJECT = '[project]\nname = "shop"\ndependencies = ["phlo[puddle]"{more}]\n'


class _Project:
    """A project whose packages are only names, since nothing here needs their code."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.packages = {"phlo": "0.20.0"}
        self.restarted: list[str] = []

    def install(self, packages: list[str]) -> str:
        self.packages |= dict.fromkeys(packages, "1.0")
        more = "".join(f', "{name}>=1.0"' for name in packages)
        (self.root / "pyproject.toml").write_text(_PYPROJECT.format(more=more))
        return "project"

    def drop(self, root: Path, package: str) -> None:
        (root / "pyproject.toml").write_text(_PYPROJECT.format(more=""))

    def uninstall(self, packages: list[str]) -> None:
        for name in packages:
            del self.packages[name]

    def fivetran(self) -> tuple[bool, bool]:
        tool = next(tool for tool in tools_of(self.root) if tool.name == "fivetran")
        return tool.added, tool.comes_along


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Project:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    (tmp_path / "pyproject.toml").write_text(_PYPROJECT.format(more=""))
    monkeypatch.chdir(tmp_path)
    made = _Project(tmp_path)
    monkeypatch.setattr(package_tools, "installed_packages", lambda: made.packages)
    monkeypatch.setattr(project_install, "install_packages", made.install)
    monkeypatch.setattr(project_install, "drop_from_project", made.drop)
    monkeypatch.setattr(package_tools, "uninstall", made.uninstall)
    monkeypatch.setattr(containerless, "package_readers", lambda _root: [Part("phlo-api", "API")])
    monkeypatch.setattr(processes, "restart", made.restarted.extend)
    return made


def _run(command, *words: str) -> Result:
    return CliRunner().invoke(command, list(words))


def _data(result: Result) -> dict:
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_it_is_added_and_taken_out_again(project: _Project) -> None:
    change = _data(_run(add_cmd, "fivetran", "--check", "--json"))
    assert (change["packages"], change["starts"], change["complete"]) == (
        ["phlo-fivetran"],
        [],
        True,
    )
    assert [part["name"] for part in change["restarts"]] == ["phlo-api"]
    assert project.fivetran() == (False, False)

    added = _run(add_cmd, "fivetran")
    assert added.exit_code == 0, added.output
    assert "How to use Fivetran: https://phlohouse.com/docs/" in added.output
    assert project.fivetran() == (True, False)
    assert project.restarted == ["phlo-api"]
    # A second time there is nothing to do, and nothing restarts.
    assert _data(_run(add_cmd, "fivetran", "--check", "--json"))["restarts"] == []

    change = _data(_run(remove_cmd, "fivetran", "--check", "--json"))
    assert change["removes_packages"] == ["phlo-fivetran"]
    assert _data(_run(remove_cmd, "fivetran", "--yes", "--json"))["removed"] == ["fivetran"]
    assert project.fivetran() == (False, False)
    assert project.restarted == ["phlo-api", "phlo-api"]


def test_one_that_came_with_another_package_stays(project: _Project) -> None:
    project.packages["phlo-fivetran"] = "1.0"
    assert project.fivetran() == (True, True)
    refused = _run(remove_cmd, "fivetran", "--yes")
    assert refused.exit_code != 0 and "so it stays" in refused.output


def test_one_that_is_not_there_cannot_be_taken_out(project: _Project) -> None:
    refused = _run(remove_cmd, "fivetran", "--yes")
    assert refused.exit_code != 0 and "is not in this project" in refused.output


def test_a_failed_install_leaves_the_project_as_it_was(
    project: _Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (project.root / "pyproject.toml").read_text()

    def fail(_packages: list[str]) -> str:
        (project.root / "pyproject.toml").write_text("half")
        raise project_install.PluginInstallError("no network")

    monkeypatch.setattr(project_install, "install_packages", fail)
    failed = _run(add_cmd, "fivetran")
    assert failed.exit_code != 0 and "no network" in failed.output
    assert (project.root / "pyproject.toml").read_text() == before
    assert project.restarted == []


def test_it_is_not_mixed_with_services(project: _Project) -> None:
    refused = _run(add_cmd, "fivetran", "--service", "pgweb")
    assert refused.exit_code != 0 and "phlo services add fivetran" in refused.output


def test_taking_out_a_package_that_another_one_needs_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "uv.lock").write_text('[[package]]\nname = "phlo-sling"\nversion = "1.0"\n')
    monkeypatch.setattr(project_install.shutil, "which", lambda _name: "true")
    with pytest.raises(project_install.PluginInstallError, match="Another package"):
        project_install.drop_from_project(tmp_path, "phlo-sling")
