"""A new dbt project keeps the files dbt generates out of git."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from phlo_dbt.scaffold import write_dbt_scaffold

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("path", "ignored"),
    [
        ("target/manifest.json", True),
        ("logs/dbt.log", True),
        ("dbt_packages/dbt_utils/dbt_project.yml", True),
        ("profiles/.user.yml", True),
        ("dbt_project.yml", False),
        ("models/silver/events.sql", False),
    ],
)
def test_scaffold_ignores_only_what_dbt_generates(tmp_path: Path, path: str, ignored: bool) -> None:
    dbt = tmp_path / "dbt"
    write_dbt_scaffold("shop", dbt, tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    result = subprocess.run(["git", "-C", str(tmp_path), "check-ignore", "-q", str(dbt / path)])

    assert (result.returncode == 0) is ignored
