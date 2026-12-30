"""Shared, mtime-aware YAML reads for package and directory service manifests."""

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from phlo.yaml_reader import load_yaml


def _clone(value: Any) -> Any:
    """Copy the dicts, lists and scalars of a manifest, faster than ``deepcopy`` does."""
    if isinstance(value, dict):
        return {k: _clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone(item) for item in value]
    if value is None or isinstance(value, (str, int, float)):
        return value
    return deepcopy(value)  # YAML can also hold sets, and tuples of dicts


@lru_cache(maxsize=256)
def _read_yaml(path: Path, mtime_ns: int) -> dict[str, Any]:
    with path.open(encoding="utf-8") as file_handle:
        data = load_yaml(file_handle)
    if not isinstance(data, dict):
        raise ValueError(f"Service definition must be a mapping: {path}")
    return data


def load_service_yaml(path: Path) -> dict[str, Any]:
    """Return independent data without reparsing unchanged manifest files."""
    path = path.resolve()
    return _clone(_read_yaml(path, path.stat().st_mtime_ns))


def refresh() -> None:
    """Forget parsed manifests, including files whose mtime was preserved."""
    _read_yaml.cache_clear()
