"""The installs that uv has to build, kept between CI jobs."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "workspace_installs", ROOT / "scripts/workspace_installs.py"
)
assert SPEC is not None and SPEC.loader is not None
installs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installs)

pytestmark = [
    pytest.mark.skipif(sys.platform != "linux", reason="CI's Linux jobs keep the installs"),
    pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv"),
]


def _uv(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["uv", *arguments, "--offline"], cwd=root, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stderr


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A workspace of two packages, whose build backend is one local file without needs."""
    root = tmp_path / "workspace"
    for name in ("one", "two"):
        package = root / "packages" / name
        (package / "src" / name).mkdir(parents=True)
        (package / "src" / name / "__init__.py").write_text(f"NAME = {name!r}\n")
        (package / "pyproject.toml").write_text(
            f'[project]\nname = "{name}"\nversion = "1.0"\nrequires-python = ">=3.12"\n'
            '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
        )
        (package / "backend.py").write_text(
            "import base64, hashlib, pathlib, zipfile\n"
            "def build_editable(out, config_settings=None, metadata_directory=None):\n"
            f"    name, info = {name!r}, {name!r} + '-1.0.dist-info'\n"
            "    files = {name + '.pth': str(pathlib.Path('src').resolve()) + '\\n',\n"
            "        info + '/METADATA': f'Metadata-Version: 2.1\\nName: {name}\\nVersion: 1.0\\n',\n"
            "        info + '/WHEEL': 'Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n'}\n"
            "    files[info + '/RECORD'] = ''.join(f'{path},,\\n' for path in [*files, info + '/RECORD'])\n"
            "    wheel = f'{name}-1.0-py3-none-any.whl'\n"
            "    with zipfile.ZipFile(pathlib.Path(out, wheel), 'w') as archive:\n"
            "        for path, text in files.items():\n"
            "            archive.writestr(path, text)\n"
            "    return wheel\n"
        )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "all"\nversion = "1.0"\nrequires-python = ">=3.12"\n'
        'dependencies = ["one", "two"]\n'
        '[tool.uv.workspace]\nmembers = ["packages/*"]\n'
        "[tool.uv.sources]\none = {workspace = true}\ntwo = {workspace = true}\n"
    )
    _uv(root, "venv", "--python", sys.executable, ".venv")
    _uv(root, "sync", "--python", sys.executable)
    return root


def _fresh_checkout(root: Path) -> None:
    """Give the files new times and an empty environment, as the next job has them."""
    shutil.rmtree(root / ".venv")
    for package in list((root / "packages").iterdir()):
        shutil.copytree(package, package.with_suffix(".new"), copy_function=shutil.copy)
        shutil.rmtree(package)
        package.with_suffix(".new").rename(package)
    _uv(root, "venv", "--python", sys.executable, ".venv")


def test_uv_builds_only_the_packages_that_changed(workspace: Path, tmp_path: Path) -> None:
    archive = tmp_path / "kept/installs.tar"
    assert installs.save(archive, workspace / ".venv", workspace) == 2
    _fresh_checkout(workspace)
    project = workspace / "packages/two/pyproject.toml"
    project.write_text(project.read_text() + "# changed\n")

    assert installs.restore(archive, workspace / ".venv", workspace) == (1, 2)
    synced = _uv(workspace, "sync", "--python", sys.executable)

    assert "Built two @" in synced
    assert "Built one @" not in synced
    names = subprocess.check_output(
        [workspace / ".venv/bin/python", "-c", "import one, two; print(one.NAME, two.NAME)"],
        text=True,
    )
    assert names == "one two\n"


def test_uv_checks_every_package_without_the_kept_installs(workspace: Path) -> None:
    """The control: uv does rebuild after a fresh checkout, which is what the script saves."""
    _fresh_checkout(workspace)
    synced = _uv(workspace, "sync", "--python", sys.executable)
    assert "Built one @" in synced and "Built two @" in synced


def test_installs_of_another_folder_stay_out(workspace: Path, tmp_path: Path) -> None:
    archive = tmp_path / "installs.tar"
    installs.save(archive, workspace / ".venv", workspace)
    other = tmp_path / "elsewhere"
    workspace.rename(other)
    _uv(other, "venv", "--clear", "--python", sys.executable, ".venv")
    assert installs.restore(archive, other / ".venv", other) == (0, 2)
    assert not list((other / ".venv").rglob("*.dist-info"))


def test_a_new_module_or_build_setting_changes_the_digest(workspace: Path) -> None:
    package = workspace / "packages/one"
    before = installs.digest(package)
    (package / "src/one/more.py").write_text("")
    (package / "src/one.egg-info").mkdir()
    assert installs.digest(package) == before
    (package / "src/another").mkdir()
    after = installs.digest(package)
    assert after != before
    (package / "setup.py").write_text("")
    assert installs.digest(package) != after


def test_uv_reads_the_times_that_the_script_writes(workspace: Path) -> None:
    site = next((workspace / ".venv").glob("lib/python*/site-packages"))
    for name in ("one", "two"):
        metadata = installs.metadata_folder(site, name)
        written = json.loads((metadata / "uv_cache.json").read_text())
        assert installs.uv_times(workspace / "packages" / name) == written


def test_the_key_follows_what_uv_builds(workspace: Path) -> None:
    before = installs.cache_key(workspace)
    (workspace / "packages/one/src/one/more.py").write_text("")
    assert installs.cache_key(workspace) == before
    (workspace / "packages/one/README.md").write_text("new")
    assert installs.cache_key(workspace) != before


def test_a_package_without_a_wheel_is_kept_until_its_source_changes(tmp_path: Path) -> None:
    lock = (
        '[[package]]\nname = "built-it"\nversion = "1.0"\n'
        'source = {{ registry = "https://pypi.org/simple" }}\nsdist = {{ hash = "sha256:{}" }}\n'
        '[[package]]\nname = "with-wheel"\nversion = "1.0"\n'
        'source = {{ registry = "https://pypi.org/simple" }}\nwheels = [{{ hash = "x" }}]\n'
    )
    (tmp_path / "uv.lock").write_text(lock.format("a"))
    venv = tmp_path / ".venv"
    metadata = venv / "lib/python3.12/site-packages/built_it-1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "RECORD").write_text("../../../bin/built-it,,\nbuilt_it-1.0.dist-info/RECORD,,\n")
    (venv / "bin").mkdir()
    (venv / "bin/built-it").write_text("program")
    archive = tmp_path / "installs.tar"
    assert installs.save(archive, venv, tmp_path) == 1

    (venv / "bin/built-it").unlink()
    (tmp_path / "uv.lock").write_text(lock.format("b"))
    assert installs.restore(archive, venv, tmp_path) == (0, 1)
    (tmp_path / "uv.lock").write_text(lock.format("a"))
    assert installs.restore(archive, venv, tmp_path) == (1, 1)
    assert (venv / "bin/built-it").read_text() == "program"
