"""Execute container install blocks with uv and an offline, minimal wheelhouse."""

import os
import re
import shlex
import shutil
import subprocess
import venv
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _install_block(package: str) -> str:
    dockerfile = REPO_ROOT / "packages" / package / "src" / package.replace("-", "_") / "Dockerfile"
    blocks = re.findall(r"^RUN (.*)$", dockerfile.read_text().replace("\\\n", " "), re.MULTILINE)
    return next(
        block
        for block in blocks
        if "PHLO_REQUIREMENT=" in block or "PHLO_DBT_REQUIREMENT=" in block
    )


def _wheel(wheelhouse: Path, name: str, version: str, requirements: tuple[str, ...] = ()) -> None:
    normalized = name.replace("-", "_")
    dist_info = f"{normalized}-{version}.dist-info"
    with zipfile.ZipFile(wheelhouse / f"{normalized}-{version}-py3-none-any.whl", "w") as wheel:
        wheel.writestr(f"{normalized}/__init__.py", "")
        wheel.writestr(f"{normalized}/__main__.py", "print('installed dependency')\n")
        metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        if name == "phlo":
            metadata += "Provides-Extra: defaults\n"
        metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in requirements)
        wheel.writestr(f"{dist_info}/METADATA", metadata)
        wheel.writestr(
            f"{dist_info}/WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        wheel.writestr(f"{dist_info}/RECORD", "")


def _install(
    tmp_path: Path,
    package: str,
    *,
    compatible: bool,
    cryptography_version: str = "48.0.1",
) -> subprocess.CompletedProcess[str]:
    uv = shutil.which("uv")
    assert uv, "container install regression tests require uv"
    environment = tmp_path / "environment"
    venv.EnvBuilder(symlinks=True).create(environment)
    python = environment / "bin" / "python"
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    _wheel(wheelhouse, "phlo", "0.18.0", ('phlo-api==0.18.0; extra == "defaults"',))
    _wheel(
        wheelhouse,
        "phlo-api",
        "0.18.0",
        ("phlo>=0.18,<0.19", "phlo-postgres<0.17", "uvicorn>=0.38"),
    )
    _wheel(
        wheelhouse,
        "phlo-postgres",
        "0.16.0",
        ("phlo>=0.18,<0.19" if compatible else "phlo>=0.17,<0.18",),
    )
    for name, version in (
        ("uvicorn", "0.38.0"),
        ("phlo-dbt", "0.18.0"),
        ("phlo-dagster", "0.18.0"),
        ("dagster-webserver", "1.13.0"),
        ("dagster-postgres", "0.29.0"),
        ("psycopg", "3.3.0"),
        ("sqlalchemy", "2.0.0"),
        ("PyJWT", "2.13.0"),
        ("cryptography", cryptography_version),
    ):
        _wheel(wheelhouse, name, version)
    # Only redirect image paths/interpreters and the Alpine cleanup command.
    # Keep the production shell conditionals and uv arguments intact.
    script = _install_block(package).replace("/opt/phlo-wheelhouse", shlex.quote(str(wheelhouse)))
    script = script.replace(
        "/tmp/phlo-url-requirements.txt", shlex.quote(str(tmp_path / "urls.txt"))
    )
    # The cache removal must never reach the cache of whoever runs this test.
    script = script.replace("/root/", f"{shlex.quote(str(tmp_path / 'root'))}/")
    script = script.replace("--system", f"--python {shlex.quote(str(python))}")
    script = script.replace("python -c", f"{shlex.quote(str(python))} -c")
    script = script.replace("apk del .build-deps", "echo build-deps-cleaned")
    env = {
        **os.environ,
        "PATH": f"{Path(uv).parent}:{os.environ['PATH']}",
        "UV_OFFLINE": "true",
        "UV_NO_INDEX": "true",
        "UV_FIND_LINKS": str(wheelhouse),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
        "PHLO_VERSION": "0.18.0",
        "PHLO_API_VERSION": "0.18.0",
        "PHLO_DBT_VERSION": "0.18.0",
        "PHLO_DAGSTER_VERSION": "0.18.0",
        "PHLO_WHEELHOUSE": "wheelhouse",
        "PHLO_UV_LOCKED": "",
        "PHLO_GIT_SOURCE": "",
    }
    shell = "/bin/sh" if package == "phlo-api" else "/bin/bash"
    return subprocess.run([shell, "-c", script], env=env, capture_output=True, text=True)


@pytest.mark.parametrize("package", ["phlo-api", "phlo-dagster"])
def test_container_install_rejects_unsatisfiable_wheel_dependencies(
    tmp_path: Path, package: str
) -> None:
    result = _install(tmp_path, package, compatible=False)
    assert "No solution found" in result.stderr
    assert result.returncode != 0, result.stdout + result.stderr


def test_dagster_install_rejects_unsatisfied_security_requirement(tmp_path: Path) -> None:
    result = _install(tmp_path, "phlo-dagster", compatible=True, cryptography_version="47.0.0")
    assert "No solution found" in result.stderr
    assert "cryptography>=48.0.1" in result.stderr
    assert result.returncode != 0, result.stdout + result.stderr


@pytest.mark.parametrize("package", ["phlo-api", "phlo-dagster"])
def test_container_install_includes_runtime_dependencies(tmp_path: Path, package: str) -> None:
    result = _install(tmp_path, package, compatible=True)
    assert result.returncode == 0, result.stdout + result.stderr
    python = tmp_path / "environment" / "bin" / "python"
    assert (
        subprocess.check_output([str(python), "-I", "-m", "uvicorn"], text=True).strip()
        == "installed dependency"
    )
    subprocess.run(["uv", "pip", "check", "--python", str(python)], check=True)


def _install_steps() -> list[tuple[str, str, str]]:
    """Every (Dockerfile, shell, command) that installs with uv."""
    steps = []
    for dockerfile in sorted((REPO_ROOT / "packages").glob("*/src/**/Dockerfile*")):
        source = re.sub(r"^ *#.*\n", "", dockerfile.read_text(), flags=re.MULTILINE)
        shell = "/bin/bash" if '"/bin/bash"' in source else "/bin/sh"
        for block in re.findall(r"^RUN (.*)$", source.replace("\\\n", " "), re.MULTILINE):
            if re.search(r"\buv (pip install|sync)\b", block):
                steps.append((dockerfile.relative_to(REPO_ROOT).as_posix(), shell, block))
    return steps


def test_image_steps_that_install_remove_the_uv_cache() -> None:
    # uv links installed files to its cache. Removed in a later step, the cache stays in the
    # image and scanners skip the files linked to it, so vulnerable packages go unreported.
    keep = [
        f"{dockerfile}: {block[:80]}"
        for dockerfile, _shell, block in _install_steps()
        if "--no-cache" not in block and "rm -rf /root/.cache" not in block
    ]
    assert keep == []


@pytest.mark.parametrize(
    ("dockerfile", "shell", "block", "locked"),
    [
        (*step, locked)
        for step in _install_steps()
        for locked in ("true", "")
        # Leave out the mode in which a step installs nothing.
        if f'"$PHLO_UV_LOCKED" {"!=" if locked else "="} "true"' not in step[2]
    ],
)
def test_a_failed_install_fails_the_image_build(
    tmp_path: Path, dockerfile: str, shell: str, block: str, locked: str
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        (project / name).write_text("present\n")
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text("#!/bin/sh\necho uv-ran\nexit 3\n")
    uv.chmod(0o755)
    script = block.replace("/root/", f"{tmp_path}/root/").replace("/tmp/project", str(project))
    result = subprocess.run(
        [shell, "-c", script],
        env={
            "PATH": f"{uv.parent}:/usr/bin:/bin",
            "PHLO_UV_LOCKED": locked,
            # The build arguments a step reads under `set -u`, at their empty defaults.
            **dict.fromkeys(
                ("PHLO_VERSION", "PHLO_API_VERSION", "PHLO_GIT_SOURCE", "PHLO_WHEELHOUSE"), ""
            ),
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert "uv-ran" in result.stdout, f"{dockerfile}: {result.stderr}"
    assert result.returncode != 0
