"""Shared CLI utilities for schema commands.

Discovers Pandera schema classes from configured search paths, renders Rich
tables for listings, performs basic schema-file syntax checks, and
classifies schema changes as SAFE, WARNING, or BREAKING.
"""

import hashlib
import importlib
import importlib.util
import os
import sys
from importlib import import_module
from pathlib import Path
from typing import Optional

from phlo.config.process import get_process_settings
from phlo.logging import get_logger

from phlo_pandera.settings import get_settings

logger = get_logger(__name__)


def _default_schema_search_paths() -> list[str]:
    """Search paths from PHLO_SCHEMA_SEARCH_PATHS, else project or local examples/workflows."""
    env_paths = get_settings().schema_search_paths
    if env_paths is not None:
        return env_paths

    project_root = get_process_settings().phlo_project_path
    if project_root:
        return [
            str(Path(project_root) / "examples"),
            str(Path(project_root) / "workflows"),
        ]

    return ["examples", "workflows"]


def validate_schema_file(schema_path: Path) -> None:
    """Validate basic schema file syntax and structure."""
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema file not found: {schema_path}")

    content = schema_path.read_text()
    checks = {
        "Has imports": "import" in content.lower(),
        "Has class definition": "class " in content,
        "Has docstring": '"""' in content or "'''" in content,
        "Valid Python": True,
    }

    try:
        compile(content, str(schema_path), "exec")
    except SyntaxError as exc:
        checks["Valid Python"] = False
        raise ValueError(f"Syntax error in {schema_path}: {exc}") from exc

    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise ValueError(f"Schema validation failed for {schema_path}: {', '.join(failed)}")


def _scan_schema_file(path: Path, py_file: Path, data_frame_model: type, schemas: dict) -> None:
    import inspect

    try:
        parts = py_file.relative_to(path.parent).parts[:-1] + (py_file.stem,)
        module_name = ".".join(parts)

        try:
            module = import_module(module_name)
        except ModuleNotFoundError as exc:
            # A standalone search directory need not be an importable package.
            # Do not retry a schema whose own dependency import failed.
            if not exc.name or not (
                module_name == exc.name or module_name.startswith(f"{exc.name}.")
            ):
                raise
            module_name = (
                f"phlo_schema_{hashlib.sha256(str(py_file.resolve()).encode()).hexdigest()[:16]}"
            )
            spec = importlib.util.spec_from_file_location(module_name, py_file)
            if spec is None or spec.loader is None:
                return
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

        module_file = getattr(module, "__file__", None)
        if module_file is None or Path(module_file).resolve() != py_file.resolve():
            logger.warning(
                "schema_discovery_origin_mismatch",
                schema_file=str(py_file),
                module_file=module_file,
            )
            return

        for name, obj in inspect.getmembers(module):
            if (
                inspect.isclass(obj)
                and issubclass(obj, data_frame_model)
                and obj is not data_frame_model
                and obj.__module__ == module.__name__
            ):
                setattr(obj, "__phlo_schema_source_path__", str(py_file.resolve()))
                schemas[name] = obj
    except Exception:
        logger.warning(
            "schema_discovery_file_scan_failed",
            search_path=str(path),
            schema_file=str(py_file),
        )


#: Directories a dbt project writes its build output, logs and installed
#: packages to. They hold no schema modules but can hold thousands of files.
_DBT_OUTPUT_DIRS = frozenset({"target", "logs", "dbt_packages"})


def _schema_files(path: Path) -> list[Path]:
    """``schemas/*.py`` files under ``path``, as ``path.glob("**/schemas/*.py")``.

    The walk skips hidden directories, ``__pycache__`` and ``node_modules``,
    and a dbt project's output directories, which can hold thousands of files
    (a medium project's ``target`` made each discovery take about 65 ms).
    It does not follow directory symlinks, so a link cycle cannot loop it.
    """
    found = []
    for directory, subdirectories, files in os.walk(path):
        in_dbt_project = "dbt_project.yml" in files
        subdirectories[:] = [
            name
            for name in subdirectories
            if not name.startswith(".")
            and name not in {"__pycache__", "node_modules"}
            and not (in_dbt_project and name in _DBT_OUTPUT_DIRS)
        ]
        if directory != str(path) and Path(directory).name == "schemas":
            found.extend(Path(directory) / name for name in files if name.endswith(".py"))
    return found


def discover_pandera_schemas(
    search_paths: Optional[list[str]] = None,
) -> dict[str, type]:
    """Discover DataFrameModel subclasses under the search paths, mapping name to class."""
    from pandera.pandas import DataFrameModel

    if search_paths is None:
        search_paths = _default_schema_search_paths()

    schemas = {}

    for search_path in search_paths:
        path = Path(search_path).resolve()
        if not path.exists():
            continue

        import_root = str(path.parent.resolve())
        old_path = list(sys.path)
        sys.path.insert(0, import_root)

        # Isolate the whole package once, including preloaded descendants.
        # Imports share class identities within this root's discovery session;
        # the finally block restores process imports so later sessions refresh.
        old_modules = dict(sys.modules)
        try:
            package_name = path.name.split(".")[0]
            for module_name in old_modules:
                if module_name == package_name or module_name.startswith(f"{package_name}."):
                    sys.modules.pop(module_name, None)
            importlib.invalidate_caches()
            for py_file in _schema_files(path):
                if py_file.name.startswith("_"):
                    continue
                _scan_schema_file(path, py_file, DataFrameModel, schemas)
        finally:
            for module_name in set(sys.modules) - set(old_modules):
                sys.modules.pop(module_name, None)
            for module_name, module in old_modules.items():
                if sys.modules.get(module_name) is not module:
                    sys.modules[module_name] = module
            sys.path[:] = old_path

    return schemas


def classify_schema_change(old_schema: dict, new_schema: dict) -> tuple[str, list[str]]:
    """Compare column sets and types; returns (SAFE|WARNING|BREAKING, detail messages)."""
    old_cols = set(old_schema.keys())
    new_cols = set(new_schema.keys())

    added = new_cols - old_cols
    removed = old_cols - new_cols
    changed = old_cols & new_cols

    details = []
    severity = "SAFE"

    if removed:
        details.append(f"Removed columns: {', '.join(removed)}")
        severity = "BREAKING"

    type_changes = []
    for col in changed:
        if old_schema[col] != new_schema[col]:
            type_changes.append(f"{col}: {old_schema[col]} -> {new_schema[col]}")

    if type_changes:
        details.append(f"Type changes: {', '.join(type_changes)}")
        severity = "BREAKING"

    if added:
        details.append(f"Added columns: {', '.join(added)}")
        if severity == "SAFE":
            severity = "SAFE"

    if not details:
        details.append("No changes detected")

    return severity, details
