"""The phlo that uv installed as a tool hands over to the project's own."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENTRY = Path(__file__).parents[2] / "src/phlo/cli/entry.py"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are shell scripts")

_STAND_IN = """#!/bin/sh
printf '%s|' "PROJECT" "$VIRTUAL_ENV" "$@"
command -v phlo
exit 7
"""


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _give_phlo(root: Path) -> None:
    _script(root / ".venv/bin/phlo", _STAND_IN)
    (root / ".venv/bin/python").symlink_to(sys.executable)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "shop"
    (root / "domains/sales").mkdir(parents=True)
    (root / "phlo.yaml").write_text("name: shop\n")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "shop"\ndependencies = ["phlo[puddle]>=0.21"]\n'
    )
    return root


def _run(
    tmp_path: Path,
    cwd: Path,
    *args: str,
    tool: bool = True,
    uv: str | None = None,
    **more_env: str,
) -> subprocess.CompletedProcess[str]:
    """Run the entry point with a stand-in for the installed phlo, which prints ITSELF."""
    prefix = tmp_path / "tool"
    prefix.mkdir()
    if tool:
        (prefix / "uv-receipt.toml").write_text("[tool]\n")
    programs = tmp_path / "programs"
    programs.mkdir()
    if uv is not None:
        _script(programs / "uv", uv)
    code = (
        "import runpy, sys, types\n"
        f"sys.prefix = {str(prefix)!r}\n"
        "own = types.ModuleType('phlo.cli.main')\n"
        "own.main = lambda: print('ITSELF', *sys.argv[1:])\n"
        "for name in ('phlo', 'phlo.cli'):\n"
        "    sys.modules[name] = types.ModuleType(name)\n"
        "sys.modules['phlo.cli.main'] = own\n"
        f"runpy.run_path({str(ENTRY)!r})['main']()\n"
    )
    env = {"PATH": f"{programs}{os.pathsep}/usr/bin{os.pathsep}/bin", "VIRTUAL_ENV": "/elsewhere"}
    env.update(more_env)
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("folder", [".", "domains/sales"])
def test_it_becomes_the_projects_phlo(tmp_path: Path, project: Path, folder: str) -> None:
    _give_phlo(project)
    done = _run(tmp_path, project / folder, "run", "two words", "--json")
    venv = project / ".venv"
    assert done.stdout == f"PROJECT|{venv}|run|two words|--json|{venv}/bin/phlo\n"
    assert done.returncode == 7


@pytest.mark.parametrize(
    "args",
    [("init", "other"), ("--no-color", "init", "other"), ("upgrade", "--relaunched", "plan")],
)
def test_init_and_a_relaunched_upgrade_stay_here(
    tmp_path: Path, project: Path, args: tuple[str, ...]
) -> None:
    _give_phlo(project)
    assert _run(tmp_path, project, *args).stdout == f"ITSELF {' '.join(args)}\n"


def test_a_phlo_that_is_no_uv_tool_stays_here(tmp_path: Path, project: Path) -> None:
    _give_phlo(project)
    assert _run(tmp_path, project, "status", tool=False).stdout == "ITSELF status\n"


def test_outside_a_project_it_stays_here(tmp_path: Path) -> None:
    assert _run(tmp_path, tmp_path, "status").stdout == "ITSELF status\n"


@pytest.mark.parametrize("needs", [[], ["phlo-files"], ["phlo.other"]])
def test_a_project_that_does_not_install_phlo_is_left_alone(
    tmp_path: Path, project: Path, needs: list[str]
) -> None:
    (project / "pyproject.toml").write_text(
        f'[project]\nname = "shop"\ndependencies = {json.dumps(needs)}\n'
    )
    done = _run(tmp_path, project, "status", uv="#!/bin/sh\necho called; exit 1\n")
    assert (done.stdout, done.stderr) == ("ITSELF status\n", "")


def test_it_installs_the_projects_packages_first(tmp_path: Path, project: Path) -> None:
    uv = f"""#!/bin/sh
echo "uv $* in $(pwd) for [$VIRTUAL_ENV]"
mkdir -p .venv/bin
ln -sf {sys.executable} .venv/bin/python
cat > .venv/bin/phlo <<'END'
{_STAND_IN}END
chmod +x .venv/bin/phlo
"""
    done = _run(tmp_path, project / "domains", "status", "--json", uv=uv)
    assert done.stdout == f"PROJECT|{project}/.venv|status|--json|{project}/.venv/bin/phlo\n"
    assert f"uv sync in {project} for []" in done.stderr


def test_a_python_that_is_gone_is_installed_again(tmp_path: Path, project: Path) -> None:
    _give_phlo(project)
    (project / ".venv/bin/python").unlink()
    (project / ".venv/bin/python").symlink_to(tmp_path / "gone")
    done = _run(tmp_path, project, "status", uv="#!/bin/sh\nexit 3\n")
    assert done.returncode == 3
    assert "could not install this project's packages" in done.stderr


@pytest.mark.parametrize(
    "args", [(), ("--help",), ("run", "--help"), ("help", "run"), ("--version",)]
)
def test_help_does_not_install_anything(
    tmp_path: Path, project: Path, args: tuple[str, ...]
) -> None:
    done = _run(tmp_path, project, *args, uv="#!/bin/sh\nexit 3\n")
    assert done.stdout.startswith("ITSELF")
    assert done.stderr == ""


def test_completion_does_not_install_anything(tmp_path: Path, project: Path) -> None:
    done = _run(tmp_path, project, "st", uv="#!/bin/sh\nexit 3\n", _PHLO_COMPLETE="zsh_complete")
    assert (done.stdout, done.stderr) == ("ITSELF st\n", "")


def test_without_uv_it_says_what_is_missing(tmp_path: Path, project: Path) -> None:
    done = _run(tmp_path, project, "status")
    assert (done.returncode, done.stdout) == (1, "")
    assert "needs uv on PATH" in done.stderr


def test_the_phlo_command_starts_here() -> None:
    pyproject = (Path(__file__).parents[2] / "pyproject.toml").read_text()
    assert 'phlo = "phlo.cli.entry:main"' in pyproject
