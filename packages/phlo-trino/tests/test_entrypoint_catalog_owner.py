"""Trino's entrypoint must leave the generated catalogue directory owned by the host user."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

import phlo_trino

PACKAGE = Path(phlo_trino.__file__).parent
ENTRYPOINTS = [PACKAGE / "entrypoint.sh", PACKAGE / "tls" / "entrypoint.sh"]
TRINO_UID = "1000"


def _run(entrypoint: Path, tmp_path: Path, *, owner: str, group: str) -> tuple[str, str]:
    """Run the root branch of ``entrypoint`` against a fake /etc/trino; return (chroot, log)."""
    etc = tmp_path / "etc"
    (etc / "catalog").mkdir(parents=True)
    for name in ("config.properties", "jvm.config", "node.properties", "QueryIdentities.java"):
        (etc / name).write_text("x\n")
    for name in ("iceberg.properties", "iceberg_dev.properties", "delta.properties"):
        (etc / "catalog" / name).write_text("x\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "log"
    stubs = {
        # `id -u` is root; `id -u trino` is Trino's uid.
        "id": f'if [ "$#" = 2 ]; then echo {TRINO_UID}; else echo 0; fi',
        # Ownership of the catalog directory as the host bind mount shows it.
        "stat": f'case "$2" in %u) case "$3" in *.properties) echo 1001;; *) echo {owner};; esac;; '
        f"%g) echo {group};; esac",
        "chown": f'echo "chown $*" >> {log}',
        "chgrp": "true",
        "chmod": "true",
        "chroot": 'echo "$@"',
        "java": "true",
    }
    for name, body in stubs.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "entrypoint.sh"
    script.write_text(entrypoint.read_text().replace("/etc/trino", str(etc)))
    result = subprocess.run(
        ["sh", str(script), "trino-server"],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "PHLO_QUERY_AUTH": ""},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout, log.read_text() if log.exists() else ""


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS, ids=["plain", "tls"])
def test_trino_joins_the_host_group_instead_of_taking_the_catalog_directory(
    entrypoint: Path, tmp_path: Path
) -> None:
    chroot, log = _run(entrypoint, tmp_path, owner="1001", group="1001")

    assert "--groups=trino,1001" in chroot
    assert "catalog" not in log


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS, ids=["plain", "tls"])
def test_trino_gives_a_taken_catalog_directory_back_to_the_host_user(
    entrypoint: Path, tmp_path: Path
) -> None:
    _, log = _run(entrypoint, tmp_path, owner=TRINO_UID, group="1001")

    assert f"chown 1001 {tmp_path}/etc/catalog" in log


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS, ids=["plain", "tls"])
def test_a_root_generated_catalog_directory_still_goes_to_trino(
    entrypoint: Path, tmp_path: Path
) -> None:
    chroot, log = _run(entrypoint, tmp_path, owner="0", group="0")

    assert "--groups=trino " in chroot
    assert f"chown trino {tmp_path}/etc/catalog" in log
