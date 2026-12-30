"""Every file a package's service definitions copy into a project ships in its wheel.

A service definition (``service.yaml`` and its variants) names files by ``source:``
relative to the definition. setuptools only puts non-Python files into the wheel
when ``[tool.setuptools.package-data]`` matches them, so a source the patterns miss
works from a checkout and fails from a PyPI install (issue #1537: Trino's ``tls/``
folder). This walks every file entry anywhere in each definition, including
overlays such as ``tls.files``, and checks it against the package-data patterns.

Services are not only ``files:`` sources: sibling manifests such as
``polaris-bootstrap-daemon.yaml`` are discovered next to ``service.yaml``, and
templates, SQL and scripts are read at run time. So every non-Python file
under a package's import directory must ship too, unless it is listed in
``DEV_ONLY`` as a file that only matters in a checkout.
"""

from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Iterator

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
    yaml_paths: list[Path] = []
    for current, dirs, files in os.walk(package_dir / "src"):
        dirs[:] = [d for d in dirs if not d.endswith(_NEVER_SHIPPED)]
        current_path = Path(current)
        for filename in files:
            if filename.endswith(".yaml"):
                yaml_paths.append(current_path / filename)
    for path in sorted(yaml_paths):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if isinstance(document, dict) and "files" in document:
            yield path


def _setuptools_packages(*, with_definitions: bool = True) -> list[Path]:
    found = []
    for pyproject in sorted(PACKAGES.glob("*/pyproject.toml")):
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        if config.get("build-system", {}).get("build-backend") != "setuptools.build_meta":
            continue
        if not with_definitions or any(True for _ in _definitions(pyproject.parent)):
            found.append(pyproject.parent)
    return found


# Files that only matter in a checkout (editor, lint and container-build
# settings of the Observatory front end); everything else must ship.
DEV_ONLY = frozenset(
    {
        "phlo_minio/Dockerfile.dockerignore",
        "phlo_observatory/.dockerignore",
        "phlo_observatory/.gitignore",
        "phlo_observatory/.prettierignore",
        "phlo_observatory/knip.jsonc",
    }
)
_NEVER_SHIPPED = ("__pycache__", "node_modules", ".egg-info")


def _shipped(package_dir: Path, import_dir: Path) -> set[Path]:
    """Non-Python files setuptools puts in the wheel for ``import_dir``."""
    config = tomllib.loads((package_dir / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = config.get("tool", {}).get("setuptools", {}).get("package-data", {})
    patterns = [*package_data.get(import_dir.name, []), *package_data.get("*", [])]
    shipped: set[Path] = set()
    for pattern in patterns:
        # setuptools reads a trailing ``**`` as every file below; Path.glob
        # matches only directories with it before Python 3.13.
        expanded = [pattern, f"{pattern}/*"] if pattern.endswith("**") else [pattern]
        for glob in expanded:
            shipped.update(path.resolve() for path in import_dir.glob(glob) if path.is_file())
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


def _git_ignored(paths: list[Path]) -> set[Path]:
    """The paths git ignores (local build output, ``.env`` files); none outside a checkout."""
    if not paths:
        return set()
    result = subprocess.run(
        ["git", "check-ignore", "--stdin", "-z"],
        input="\0".join(str(path) for path in paths),
        capture_output=True,
        text=True,
        cwd=paths[0].parent,
        check=False,
    )
    return {Path(name) for name in result.stdout.split("\0") if name}


_SKIP_WALK_DIRS = frozenset({"node_modules", ".output", "dist", "__pycache__", ".git", ".venv"})


def _data_files(import_dir: Path) -> Iterator[Path]:
    import os

    candidates: list[Path] = []
    for current, dirs, files in os.walk(import_dir):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_WALK_DIRS)
        current_path = Path(current)
        for filename in sorted(files):
            path = current_path / filename
            if path.suffix not in {".py", ".pyc"}:
                candidates.append(path)
    ignored = _git_ignored(candidates)
    for path in candidates:
        relative = path.relative_to(import_dir.parent)
        if path in ignored:
            continue
        if any(part.endswith(_NEVER_SHIPPED) for part in relative.parts):
            continue
        if relative.as_posix() in DEV_ONLY:
            continue
        yield path


@pytest.mark.parametrize(
    "package_dir", _setuptools_packages(with_definitions=False), ids=lambda path: path.name
)
def test_every_data_file_is_in_package_data(package_dir: Path) -> None:
    missing: list[str] = []
    for import_dir in sorted((package_dir / "src").iterdir()):
        if not (import_dir / "__init__.py").is_file():
            continue
        shipped = _shipped(package_dir, import_dir)
        missing.extend(
            str(path.relative_to(package_dir))
            for path in _data_files(import_dir)
            if path.resolve() not in shipped
        )
    assert not missing, (
        "Files missing from the wheel (add them to [tool.setuptools.package-data], "
        "or to DEV_ONLY if only a checkout needs them):\n" + "\n".join(missing)
    )
