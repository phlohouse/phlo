"""Contract tests for the Dagster runtime image.

Text mirroring of the Dockerfile and entrypoint is deliberately avoided:
behavioral guarantees execute the packaged startup hook or build an image
and run the real entrypoint. Structural facts use parsed instructions or
the parsed service definition.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

import pytest
import yaml


def _runtime_resource(name: str) -> str:
    return resources.files("phlo_dagster").joinpath(name).read_text()


def _dockerfile_instruction_lines(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_dagster_runtime_image_is_glibc_based_for_external_binaries() -> None:
    """Sling publishes no musl build; an Alpine base would break ingest assets."""
    lines = _dockerfile_instruction_lines(_runtime_resource("Dockerfile"))
    first_from = next(line for line in lines if line.startswith("FROM "))
    assert first_from.split()[1].split("@", 1)[0] == "python:3.12-slim"


def test_dagster_service_uses_the_image_bootstrap_script() -> None:
    """The DAGSTER_HOME bind mount must not hide the image bootstrap script."""
    definition = yaml.safe_load(_runtime_resource("service.yaml"))
    assert definition["compose"]["entrypoint"] == ["/usr/local/bin/phlo-dagster-entrypoint.sh"]


def test_startup_suppresses_only_supersession_warnings_without_loading_dagster(
    tmp_path: Path,
) -> None:
    entrypoint = _runtime_resource("entrypoint.sh")
    hook = entrypoint[entrypoint.index('cat > "${SITE_PACKAGES}/sitecustomize.py"') :]
    hook = hook.split("\nEOF", 1)[0] + "\nEOF\n"
    subprocess.run(
        ["bash", "-c", hook],
        env={**os.environ, "SITE_PACKAGES": str(tmp_path)},
        check=True,
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, warnings; "
            "assert 'dagster' not in sys.modules; "
            "from dagster import SupersessionWarning; "
            "warnings.warn('supersession', SupersessionWarning); "
            "warnings.warn('ordinary', UserWarning); "
            "warnings.warn('future', FutureWarning)",
        ],
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "supersession" not in result.stderr
    assert "UserWarning: ordinary" in result.stderr
    assert "FutureWarning: future" in result.stderr


def test_dagster_runtime_entrypoint_gives_an_unmapped_uid_an_isolated_writable_home(
    tmp_path: Path,
) -> None:
    """Root bootstrap must not leave runtime telemetry or logs owned by root."""
    if shutil.which("docker") is None:
        pytest.skip("Docker is required for the runtime ownership contract")

    docker_info = subprocess.run(["docker", "info"], capture_output=True, text=True)
    if docker_info.returncode:
        pytest.skip("Docker daemon is unavailable for the runtime ownership contract")

    entrypoint = resources.files("phlo_dagster").joinpath("entrypoint.sh")
    (tmp_path / "entrypoint.sh").write_text(entrypoint.read_text())
    base = next(
        line.split()[1]
        for line in _dockerfile_instruction_lines(_runtime_resource("Dockerfile"))
        if line.startswith("FROM ")
    )
    (tmp_path / "Dockerfile").write_text(
        "\n".join(
            [
                f"FROM {base}",
                "RUN apt-get update && apt-get install --yes --no-install-recommends bash gosu",
                "RUN mkdir -p /opt/dagster",
                "COPY entrypoint.sh /usr/local/bin/phlo-dagster-entrypoint.sh",
                "RUN chmod +x /usr/local/bin/phlo-dagster-entrypoint.sh",
                'ENTRYPOINT ["/usr/local/bin/phlo-dagster-entrypoint.sh"]',
            ]
        )
    )
    image_tag = f"phlo-dagster-runtime-contract-{tmp_path.name}"
    build = subprocess.run(
        ["docker", "build", "--quiet", "--tag", image_tag, str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr

    try:
        runtime = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-e",
                "PHLO_RUNTIME_UID=12345",
                "-e",
                "PHLO_RUNTIME_GID=23456",
                image_tag,
                "sh",
                "-ec",
                'test "$(id -u)" = 12345; '
                'test "$HOME" = /var/lib/phlo-runtime; '
                'mkdir -p "$HOME/.dagster"; '
                'touch "$HOME/.dagster/telemetry"; '
                "test -f /tmp/phlo-dagster-ready; "
                "printf runtime-log >> /tmp/phlo-20260819.log; "
                "test -w /tmp/phlo-20260819.log",
            ],
            capture_output=True,
            text=True,
        )
        assert runtime.returncode == 0, runtime.stderr
    finally:
        subprocess.run(["docker", "image", "rm", "--force", image_tag], capture_output=True)


def _dev_extra_install_block(dev_root: Path) -> str:
    """The entrypoint's dev-mode extra-package install, pointed at ``dev_root``."""
    entrypoint = _runtime_resource("entrypoint.sh")
    start = entrypoint.index(
        'if [ "$PHLO_DEV_MODE" = "true" ] && [ -n "$PHLO_DEV_EXTRA_PACKAGES" ]'
    )
    end = entrypoint.index("\nfi\n", start) + len("\nfi\n")
    return entrypoint[start:end].replace("/opt/phlo-dev", str(dev_root))


def _run_dev_extra_install(tmp_path: Path, *, batch_fails: bool) -> list[list[str]]:
    """Run the block with a fake ``uv`` that records each install it is asked for."""
    dev_root = tmp_path / "dev"
    for package in ("phlo-dagster", "phlo-dlt"):
        (dev_root / "packages" / package).mkdir(parents=True)
    calls = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_uv = bin_dir / "uv"
    fake_uv.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{calls}"\n'
        # The batched install names every package; fail it on request.
        f'if [ "{int(batch_fails)}" = 1 ] && [ "$(grep -o -- "-e " <<< "$*" | wc -l)" -gt 1 ]; then\n'
        "  exit 1\n"
        "fi\n"
    )
    fake_uv.chmod(0o755)
    script = "set -euo pipefail\nuv_target=(--system)\n" + _dev_extra_install_block(dev_root)
    subprocess.run(
        ["bash", "-c", script],
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PHLO_DEV_MODE": "true",
            "PHLO_DEV_EXTRA_PACKAGES": "phlo-dagster,phlo-dlt,phlo-not-local",
        },
        check=True,
        capture_output=True,
        text=True,
    )
    return [line.split() for line in calls.read_text().splitlines()]


def test_dev_mode_installs_every_extra_package_in_one_call(tmp_path: Path) -> None:
    dev = tmp_path / "dev" / "packages"
    assert _run_dev_extra_install(tmp_path, batch_fails=False) == [
        [
            "pip",
            "install",
            "--system",
            "-e",
            str(dev / "phlo-dagster"),
            "-e",
            str(dev / "phlo-dlt"),
            "phlo-not-local",
        ]
    ]


def test_a_failed_batch_install_falls_back_to_one_package_at_a_time(tmp_path: Path) -> None:
    dev = tmp_path / "dev" / "packages"
    calls = _run_dev_extra_install(tmp_path, batch_fails=True)

    assert calls[1:] == [
        ["pip", "install", "--system", "-e", str(dev / "phlo-dagster")],
        ["pip", "install", "--system", "-e", str(dev / "phlo-dlt")],
        ["pip", "install", "--system", "phlo-not-local"],
    ]
