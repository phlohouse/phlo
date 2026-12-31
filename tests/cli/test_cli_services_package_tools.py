"""A tool that is only a package is added to the project and taken out again, with no service."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands.packages import packages_group
from phlo.cli.commands.services import containerless, package_tools, processes, uninstalled
from phlo.cli.commands.services import running as running_module
from phlo.cli.commands.services.add import add_cmd
from phlo.cli.commands.services.change_plan import Part
from phlo.cli.commands.services.remove import remove_cmd
from phlo.cli.commands.services.tools import tools_of
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.hostjobs import steps
from phlo.plugins import project_install, registry_client
from phlo.plugins.base.image_build import ImageBuildContribution
from phlo.plugins.compose import generator, service_files
from phlo.plugins.compose.artifacts import HOST_IDENTITY_LABEL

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
    registry_client.clear_registry_cache()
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


def test_any_packages_are_checked_then_installed_and_picked_up(
    project: _Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[list[str]] = []

    def check(packages: list[str]) -> project_install.PackageChange:
        looked.append(packages)
        return project_install.PackageChange(new=["lxml 6.0"], moved=["attrs 1.0 to 2.0"])

    monkeypatch.setattr(project_install, "check_packages", check)
    words = ("install", "lxml", "soupsieve")
    change = _data(_run(packages_group, *words, "--check", "--json"))
    assert (change["packages"], change["moves_packages"]) == (["lxml 6.0"], ["attrs 1.0 to 2.0"])
    assert [part["name"] for part in change["restarts"]] == ["phlo-api"]
    assert (looked, project.restarted) == ([["lxml", "soupsieve"]], [])
    assert "lxml" not in project.packages

    installed = _data(_run(packages_group, *words, "--restart", "--json"))
    assert installed == {"packages": ["lxml", "soupsieve"], "restarted": ["phlo-api"]}
    assert {"lxml", "soupsieve"} <= project.packages.keys()
    assert project.restarted == ["phlo-api"]


def test_a_check_and_a_restart_only_take_what_was_released(project: _Project) -> None:
    for option in ("--check", "--restart"):
        refused = _run(packages_group, "install", "lxml", option, "--allow-unreleased")
        assert refused.exit_code == 2 and "does not go with" in refused.output


def test_a_warehouse_brings_what_copies_its_tables(project: _Project) -> None:
    change = _data(_run(add_cmd, "snowflake", "--check", "--json"))
    assert change["packages"] == ["phlo-snowflake", "phlo-sling"]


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


@pytest.fixture
def commands(project: _Project, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What Compose is asked, for a project in containers whose files are older than its packages."""
    (project.root / "phlo.yaml").write_text("name: shop\n")
    (project.root / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    home = {"labels": {HOST_IDENTITY_LABEL: "/opt/dagster"}}
    services = {"dagster": home, "dagster-code": home, "phlo-api": {}, "trino": {"image": "x"}}
    (project.root / ".phlo" / "docker-compose.yml").write_text(json.dumps({"services": services}))
    monkeypatch.setattr(
        uninstalled, "running_services", lambda *_args: ["dagster", "phlo-api", "trino"]
    )
    asked: list[list[str]] = []

    def compose_ran(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        asked.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(running_module, "compose_base_cmd", lambda **_kwargs: ["compose"])
    monkeypatch.setattr(running_module, "run_compose", compose_ran)
    return asked


def test_with_containers_those_that_read_the_projects_packages_are_made_again(
    project: _Project, commands: list[list[str]]
) -> None:
    change = _data(_run(add_cmd, "sling", "--check", "--json"))
    assert [part["name"] for part in change["restarts"]] == ["dagster", "phlo-api"]
    again = ["compose", "up", "-d", "--no-deps", "--force-recreate", "dagster", "phlo-api"]
    added = _run(add_cmd, "sling")
    assert added.exit_code == 0, added.output
    removed = _run(remove_cmd, "sling", "--yes")
    assert removed.exit_code == 0, removed.output
    assert [sorted(command) for command in commands] == [sorted(again)] * 2


def test_the_images_get_what_an_added_package_puts_in_them(
    project: _Project, commands: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    drawing = ImageBuildContribution(
        name="drawing", extension_points=("phlo-runtime",), runtime="RUN install a-browser"
    )
    for module in (generator, service_files):
        monkeypatch.setattr(module, "image_build_contributions", lambda _root: (drawing,))
    added = _run(add_cmd, "sling", "--no-start")
    assert added.exit_code == 0, added.output
    for service in ("phlo-api", "dagster"):
        dockerfile = project.root / ".phlo" / service / "Dockerfile"
        assert "RUN install a-browser" in dockerfile.read_text()
    assert commands == []


def test_a_stack_that_cannot_be_set_up_again_leaves_the_project_as_it_was(
    project: _Project, commands: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_root: Path) -> tuple[ImageBuildContribution, ...]:
        raise ValueError("two packages contribute the same")

    monkeypatch.setattr(generator, "image_build_contributions", broken)
    files = {path: path.read_bytes() for path in project.root.rglob("*") if path.is_file()}
    failed = _run(add_cmd, "sling")
    assert failed.exit_code != 0 and "two packages contribute the same" in failed.output
    assert {path: path.read_bytes() for path in files} == files
    assert commands == []


def test_a_page_can_follow_its_steps(project: _Project, monkeypatch: pytest.MonkeyPatch) -> None:
    noted = project.root / "job.steps"
    monkeypatch.setenv(steps.STEPS_ENV, str(noted))
    monkeypatch.delenv(steps.WHOSE_ENV, raising=False)
    monkeypatch.setattr(steps, "_at_hand", None)
    for command, name in ((add_cmd, "Install its package"), (remove_cmd, "Take its package out")):
        assert (
            _run(command, "fivetran", *(["--yes"] if command is remove_cmd else [])).exit_code == 0
        )
        said = steps.read(noted)
        assert [step.name for step in said.steps] == [name]
        # What the restart itself does is not run here.
        assert said.coming == ["Stop the services", "Start the services"]
        monkeypatch.delenv(steps.WHOSE_ENV, raising=False)
        monkeypatch.setattr(steps, "_at_hand", None)
        noted.unlink()
