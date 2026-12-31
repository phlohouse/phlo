"""Installing plugin packages must never move the installed phlo."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from phlo.plugins import project_install
from phlo.plugins.compose.git_source import GitInstall
from phlo.plugins.project_install import (
    PluginInstallError,
    install_packages,
    pin_to_release,
    with_phlo,
)

RELEASE = {
    "packages": [{"name": "phlo"}, {"name": "phlo-trino"}, {"name": "phlo-grafana"}],
    "release_set": {
        "packages": [
            {"name": "phlo", "version": "0.19.0"},
            {"name": "phlo-trino", "version": "0.18.0"},
        ]
    },
}


@pytest.fixture(autouse=True)
def _release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("phlo.capabilities.support_status.load_support_manifest", lambda: RELEASE)
    monkeypatch.setattr(project_install, "installed_phlo_version", lambda: "0.19.0")
    monkeypatch.setattr(project_install, "_refresh_discovery", lambda: None)


def test_first_party_packages_are_pinned_to_the_release() -> None:
    assert pin_to_release(["phlo-trino", "Phlo_Trino[extra]>=0.1", "acme-plugin>=2"], "0.19.0") == [
        "phlo-trino==0.18.0",
        "Phlo_Trino[extra]==0.18.0",
        "acme-plugin>=2",
    ]


def test_a_first_party_package_left_out_of_the_release_is_refused() -> None:
    with pytest.raises(PluginInstallError, match="phlo-grafana is not published with phlo 0.19.0"):
        pin_to_release(["phlo-grafana"], "0.19.0")


def test_another_version_than_the_released_one_is_refused() -> None:
    with pytest.raises(PluginInstallError, match="phlo-trino 0.18.0, not ==0.1.0"):
        pin_to_release(["phlo-trino==0.1.0"], "0.19.0")
    assert pin_to_release(["phlo-trino==0.18.0"], "0.19.0") == ["phlo-trino==0.18.0"]


def test_a_phlo_from_git_brings_its_packages_from_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned = ["phlo-trino[extra]==0.18.0", "acme-plugin>=2", "./my-plugin"]
    assert with_phlo(pinned) == pinned

    def came_from(requested: str | None) -> None:
        source = GitInstall("https://example.com/phlo", "abc123", requested)
        monkeypatch.setattr("phlo.plugins.compose.git_source.git_install", lambda: source)

    came_from(None)
    trino = "phlo-trino[extra] @ git+https://example.com/phlo{}#subdirectory=packages/phlo-trino"
    assert with_phlo(pinned) == [trino.format(""), *pinned[1:]]
    came_from("main")
    assert with_phlo(pinned)[0] == trino.format("@main")
    assert with_phlo(["phlo==0.19.0", *pinned], exact=True)[:2] == [
        "phlo @ git+https://example.com/phlo@abc123",
        trino.format("@abc123"),
    ]

    # The published one of the same name is an older package.
    root = _project(tmp_path)
    calls = _fake_uv(monkeypatch, locked_phlo="0.19.0")
    install_packages(["phlo-trino"], cwd=root)
    assert [call[-1] for call in calls if call[1] == "add"] == [
        trino.format("@main").replace("[extra]", "")
    ]


def _project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "lake"\ndependencies = []\n')
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    return tmp_path


def _fake_uv(monkeypatch: pytest.MonkeyPatch, locked_phlo: str) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(command, cwd=None, **kwargs):
        calls.append(list(command))
        if command[1] == "add":
            Path(cwd, "pyproject.toml").write_text("changed by uv add\n")
            Path(cwd, "uv.lock").write_text(
                f'[[package]]\nname = "phlo"\nversion = "{locked_phlo}"\n'
            )
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(project_install.shutil, "which", lambda name: "/bin/uv")
    monkeypatch.setattr(project_install.subprocess, "run", run)
    return calls


def test_a_plugin_is_added_to_the_project_and_synced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    calls = _fake_uv(monkeypatch, locked_phlo="0.19.0")

    assert install_packages(["phlo-trino"], cwd=root / ".") == "project-env"
    assert calls == [
        ["/bin/uv", "add", "--no-sync", "--quiet", "phlo-trino==0.18.0"],
        # Pinned in the project, it would stay behind, or stop the update, when phlo moves on.
        ["/bin/uv", "add", "--no-sync", "--quiet", "phlo-trino>=0.18.0"],
        ["/bin/uv", "sync", "--inexact"],
    ]


def test_a_plugin_that_would_change_phlo_is_refused_and_the_project_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    before = (root / "pyproject.toml").read_text()
    calls = _fake_uv(monkeypatch, locked_phlo="0.17.0")

    with pytest.raises(PluginInstallError, match="would change the installed phlo"):
        install_packages(["acme-plugin"], cwd=root)

    assert (root / "pyproject.toml").read_text() == before
    assert not (root / "uv.lock").exists()
    assert [call[1] for call in calls] == ["add"]


def test_a_plugin_whose_second_step_fails_leaves_the_project_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    before = (root / "pyproject.toml").read_text()
    _fake_uv(monkeypatch, locked_phlo="0.19.0")
    add = project_install.subprocess.run

    def run(command, **kwargs):
        done = add(command, **kwargs)
        done.returncode = int("phlo-trino>=0.18.0" in command)
        return done

    monkeypatch.setattr(project_install.subprocess, "run", run)

    with pytest.raises(PluginInstallError, match="could not add"):
        install_packages(["phlo-trino"], cwd=root)

    assert (root / "pyproject.toml").read_text() == before
    assert not (root / "uv.lock").exists()


def test_outside_a_project_the_install_requires_the_installed_phlo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_uv(monkeypatch, locked_phlo="unused")

    assert install_packages(["phlo-trino"], cwd=tmp_path) == "interpreter"
    assert calls == [
        [
            "/bin/uv",
            "pip",
            "install",
            "--python",
            sys.executable,
            "phlo-trino==0.18.0",
            "phlo==0.19.0",
        ]
    ]


def test_allow_unreleased_installs_the_requested_first_party_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    calls = _fake_uv(monkeypatch, locked_phlo="0.19.0")
    warnings: list[str] = []
    monkeypatch.setattr(
        project_install.logger, "warning", lambda event, **fields: warnings.append(event)
    )

    assert install_packages(["phlo-grafana==0.1.0"], cwd=root, allow_unreleased=True) == (
        "project-env"
    )

    assert calls[0] == ["/bin/uv", "add", "--no-sync", "--quiet", "phlo-grafana==0.1.0"]
    assert warnings == ["plugin_install_unreleased_allowed"]


def test_allow_unreleased_does_not_hold_phlo_fixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    _fake_uv(monkeypatch, locked_phlo="0.17.0")

    install_packages(["phlo-trino==0.17.0"], cwd=root, allow_unreleased=True)

    assert (root / "pyproject.toml").read_text() == "changed by uv add\n"


def test_allow_unreleased_outside_a_project_installs_without_the_phlo_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_uv(monkeypatch, locked_phlo="unused")

    assert (
        install_packages(["phlo-grafana==0.1.0"], cwd=tmp_path, allow_unreleased=True)
        == "interpreter"
    )
    assert calls == [
        ["/bin/uv", "pip", "install", "--python", sys.executable, "phlo-grafana==0.1.0"]
    ]


def test_a_long_error_starts_at_a_whole_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_project(tmp_path))
    lines = [f"line {number}: because acme-plugin was not found" for number in range(100)]

    def run(command, **_kwargs):
        return subprocess.CompletedProcess(command, 1, "", "\n".join(lines))

    monkeypatch.setattr(project_install.subprocess, "run", run)
    monkeypatch.setattr(project_install.shutil, "which", lambda _name: "uv")

    with pytest.raises(PluginInstallError) as refused:
        install_packages(["acme-plugin"])

    shown = str(refused.value).partition(": ")[2].splitlines()
    assert shown[-1] == lines[-1]
    assert 1 < len(shown) < len(lines)
    assert set(shown) <= set(lines)


def test_a_check_says_what_an_install_changes_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    phlo = '[[package]]\nname = "phlo"\nversion = "0.19.0"\n'
    lock = phlo + '[[package]]\nname = "attrs"\nversion = "1.0"\n'
    (root / "uv.lock").write_text(lock)
    before = (root / "pyproject.toml").read_text()
    monkeypatch.setenv("VIRTUAL_ENV", "/of/the/page")
    where: list[Path] = []

    def run(command, cwd, env, **_):
        assert "VIRTUAL_ENV" not in env and env["UV_PYTHON"] == sys.executable
        where.append(Path(cwd))
        now = lock.replace('"1.0"', '"2.0"') + '[[package]]\nname = "lxml"\nversion = "6.0"\n'
        Path(cwd, "uv.lock").write_text(now)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(project_install.shutil, "which", lambda name: "/bin/uv")
    monkeypatch.setattr(project_install.subprocess, "run", run)

    change = project_install.check_packages(["lxml"], cwd=root)

    assert (change.new, change.moved, change.complete) == (["lxml 6.0"], ["attrs 1.0 to 2.0"], True)
    assert where and root not in where
    assert not where[0].exists()
    assert (root / "uv.lock").read_text() == lock
    assert (root / "pyproject.toml").read_text() == before


@pytest.mark.parametrize(
    "settings",
    [
        '[tool.uv.sources]\nmine = { path = "../mine" }\n',
        "[tool.uv.workspace]\nmembers = []\n",
        '[build-system]\nrequires = ["hatchling"]\n',
    ],
)
def test_a_project_with_code_beside_it_is_not_worked_out_on_a_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: str
) -> None:
    root = _project(tmp_path)
    with (root / "pyproject.toml").open("a") as file:
        file.write(settings)
    calls = _fake_uv(monkeypatch, locked_phlo="0.19.0")
    change = project_install.check_packages(["lxml"], cwd=root)
    assert (change.new, change.complete, calls) == (["lxml"], False, [])


def test_why_a_package_does_not_fit_leaves_out_the_options_of_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    monkeypatch.setattr(project_install.shutil, "which", lambda name: "/bin/uv")
    monkeypatch.setattr(
        project_install.subprocess,
        "run",
        lambda command, **_: subprocess.CompletedProcess(
            command, 1, "", "nope was not found\n\nhint: use `--frozen` to skip locking"
        ),
    )
    with pytest.raises(PluginInstallError, match="could not add nope: nope was not found$"):
        project_install.check_packages(["nope"], cwd=root)
