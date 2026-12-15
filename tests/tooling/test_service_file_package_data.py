"""Every file a package's service definitions copy into a project ships in its wheel.

A service definition (``service.yaml`` and its variants) names files by ``source:``
relative to the definition. setuptools only puts non-Python files into the wheel
when ``[tool.setuptools.package-data]`` matches them, so a source the patterns miss
works from a checkout and fails from a PyPI install (issue #1537: Trino's ``tls/``
folder). This walks every file entry anywhere in each definition, including
overlays such as ``tls.files``, and checks it against the package-data patterns.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ROOT / "packages"


def _file_specs(node: Any) -> Iterator[dict[str, Any]]:
    """File entries (``source`` + ``dest``) anywhere in a service definition."""
    if isinstance(node, dict):
        if isinstance(node.get("source"), str) and isinstance(node.get("dest"), str):
            yield node
        for value in node.values():
            yield from _file_specs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _file_specs(item)


def _definitions(package_dir: Path) -> Iterator[Path]:
    for path in sorted((package_dir / "src").rglob("*.yaml")):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if isinstance(document, dict) and "files" in document:
            yield path


def _setuptools_packages() -> list[Path]:
    found = []
    for pyproject in sorted(PACKAGES.glob("*/pyproject.toml")):
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        if config.get("build-system", {}).get("build-backend") != "setuptools.build_meta":
            continue
        if any(True for _ in _definitions(pyproject.parent)):
            found.append(pyproject.parent)
    return found


def _shipped(package_dir: Path, import_dir: Path) -> set[Path]:
    """Non-Python files setuptools puts in the wheel for ``import_dir``."""
    config = tomllib.loads((package_dir / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = config.get("tool", {}).get("setuptools", {}).get("package-data", {})
    patterns = [*package_data.get(import_dir.name, []), *package_data.get("*", [])]
    shipped: set[Path] = set()
    for pattern in patterns:
        shipped.update(path.resolve() for path in import_dir.glob(pattern) if path.is_file())
    return shipped


def _import_dir(package_dir: Path, definition: Path) -> Path:
    relative = definition.relative_to(package_dir / "src")
    return package_dir / "src" / relative.parts[0]


@pytest.mark.parametrize("package_dir", _setuptools_packages(), ids=lambda path: path.name)
def test_service_file_sources_are_in_package_data(package_dir: Path) -> None:
    missing: list[str] = []
    for definition in _definitions(package_dir):
        import_dir = _import_dir(package_dir, definition)
        shipped = _shipped(package_dir, import_dir)
        document = yaml.safe_load(definition.read_text(encoding="utf-8"))
        for spec in _file_specs(document):
            source = definition.parent / spec["source"]
            label = f"{definition.relative_to(package_dir)}: {spec['source']}"
            if not source.exists():
                missing.append(f"{label} (does not exist)")
                continue
            leaves = (
                [path for path in source.rglob("*") if path.is_file()]
                if source.is_dir()
                else [source]
            )
            missing.extend(
                f"{label} ({leaf.relative_to(import_dir)} not in package-data)"
                for leaf in leaves
                if leaf.suffix != ".py" and leaf.resolve() not in shipped
            )
    assert not missing, "Service files missing from the wheel:\n" + "\n".join(missing)
