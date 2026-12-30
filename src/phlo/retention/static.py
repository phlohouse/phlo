"""Detect configured retention without importing project code.

``phlo doctor --security`` must stay read-only and fast, so it looks for a
``retention`` argument in pipeline source (and a ``phlo/retention`` key in dbt
YAML) instead of loading the pipelines.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Any

from phlo.project_layout import DOMAINS
from phlo.retention.policy import RETENTION_METADATA_KEY

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def _source_sets_retention(path: Path) -> bool:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "retention" and not (
                    isinstance(keyword.value, ast.Constant) and keyword.value.value is None
                ):
                    return True
    return False


def retention_declared(project_root: Path, project: Mapping[str, Any] | None = None) -> bool:
    """Return whether phlo.yaml, pipeline code or dbt YAML configures any retention."""
    if (project or {}).get("retention"):
        return True
    pipelines = project_root / DOMAINS
    if not pipelines.is_dir():
        return False
    for path in pipelines.rglob("*.py"):
        if _source_sets_retention(path):
            return True
    for pattern in ("*.yml", "*.yaml"):
        for path in pipelines.rglob(pattern):
            try:
                if RETENTION_METADATA_KEY in path.read_text(encoding="utf-8"):
                    return True
            except (OSError, UnicodeDecodeError):
                continue
    return False
