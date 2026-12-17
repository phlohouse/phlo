"""Tests for the package licence check.

Every workspace package ships under phlo's AGPL-3.0-or-later with a copy of the
root LICENSE; bundled third-party code adds its licence with ``AND`` and lists
its notice.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[2] / "scripts" / "check_package_licences.py"
SPEC = importlib.util.spec_from_file_location("check_package_licences", SCRIPT_PATH)
assert SPEC and SPEC.loader
check_package_licences = importlib.util.module_from_spec(SPEC)
sys.modules["check_package_licences"] = check_package_licences
SPEC.loader.exec_module(check_package_licences)


def _workspace(tmp_path: Path, package_project: str, licence_copy: str | None = "AGPL") -> Path:
    (tmp_path / "LICENSE").write_text("AGPL", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "phlo"\nlicense = "AGPL-3.0-or-later"\n', encoding="utf-8"
    )
    package = tmp_path / "packages" / "phlo-example"
    package.mkdir(parents=True)
    (package / "pyproject.toml").write_text(
        f'[project]\nname = "phlo-example"\n{package_project}', encoding="utf-8"
    )
    if licence_copy is not None:
        (package / "LICENSE").write_text(licence_copy, encoding="utf-8")
    return package


def test_repository_packages_match_the_root_licence() -> None:
    assert check_package_licences.problems() == []


def test_matching_package_passes(tmp_path: Path) -> None:
    _workspace(tmp_path, 'license = "AGPL-3.0-or-later"\nlicense-files = ["LICENSE"]\n')

    assert check_package_licences.problems(tmp_path) == []


def test_permissive_package_fails(tmp_path: Path) -> None:
    _workspace(tmp_path, 'license = {text = "MIT"}\n')

    assert check_package_licences.problems(tmp_path) == [
        "phlo-example: license must be an SPDX string, found {'text': 'MIT'}"
    ]


def test_missing_or_stale_licence_copy_fails(tmp_path: Path) -> None:
    _workspace(
        tmp_path,
        'license = "AGPL-3.0-or-later"\nlicense-files = ["LICENSE"]\n',
        licence_copy="old text",
    )

    assert check_package_licences.problems(tmp_path) == [
        "phlo-example: LICENSE differs from the root LICENSE"
    ]

    (tmp_path / "packages" / "phlo-example" / "LICENSE").unlink()
    assert check_package_licences.problems(tmp_path) == [
        "phlo-example: license-files entry 'LICENSE' does not exist"
    ]


def test_bundled_code_needs_its_notice(tmp_path: Path) -> None:
    package = _workspace(
        tmp_path, 'license = "AGPL-3.0-or-later AND MIT"\nlicense-files = ["LICENSE"]\n'
    )

    assert check_package_licences.problems(tmp_path) == [
        "phlo-example: 'AGPL-3.0-or-later AND MIT' bundles other code; "
        "list its notice in license-files"
    ]

    (package / "NOTICE.txt").write_text("MIT", encoding="utf-8")
    (package / "pyproject.toml").write_text(
        '[project]\nname = "phlo-example"\nlicense = "AGPL-3.0-or-later AND MIT"\n'
        'license-files = ["LICENSE", "NOTICE.txt"]\n',
        encoding="utf-8",
    )
    assert check_package_licences.problems(tmp_path) == []
