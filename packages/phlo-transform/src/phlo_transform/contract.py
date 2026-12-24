"""Write a model's contract into ``phlo.toml`` from the columns it has now.

A contract lists the columns that readers count on. The engine already knows a
model's columns, and most types, from its SQL. A type that it cannot tell is read
from the table that the model built.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.cli.output import user_error

from phlo_transform.binary import run_json
from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import WORKSPACE_MARKER, TransformWorkspace, WorkspaceModel

# How the engine spells a type in a contract; it reads any other name as unknown.
_TYPES = frozenset(
    {
        *("boolean", "tinyint", "smallint", "integer", "bigint", "real", "double", "decimal"),
        *("varchar", "varbinary", "date", "time", "timestamp", "array", "map", "row"),
    }
)
_SPELLINGS = {"int": "integer", "numeric": "decimal", "char": "varchar", "string": "varchar"}


def existing_columns(root: Path, model: str) -> list[str]:
    """The columns that ``phlo.toml`` already lists for ``model``."""
    document = tomllib.loads((root / WORKSPACE_MARKER).read_text(encoding="utf-8"))
    entries = document.get("model")
    # The engine reads the name with its dots or with underscores for them.
    found: list[str] = []
    for name in (model, model.replace(".", "_")):
        entry = entries.get(name) if isinstance(entries, dict) else None
        if isinstance(entry, dict):
            found += [*(entry.get("columns") or {})]
            if "contract" in entry and not found:
                raise user_error(
                    f"{WORKSPACE_MARKER} already has a contract for {model}, without columns",
                    details=[f"Take its `contract` line out of {root / WORKSPACE_MARKER} first"],
                )
    return found


def model_columns(
    workspace: TransformWorkspace, model: WorkspaceModel, settings: TransformSettings
) -> dict[str, str | None]:
    """Each column of ``model`` with its type, None where nothing tells it."""
    report, invocation = run_json(
        workspace.binary, ["explain", model.name], settings=settings, root=workspace.root
    )
    if report is None:
        raise user_error(f"the engine could not explain {model.name}: {invocation.stderr.strip()}")
    compiled = report["model"]["model"]["columns"]
    columns = {str(column["name"]): contract_type(column["data_type"]) for column in compiled}
    if columns and all(columns.values()):
        return columns
    built = _built_columns(model.relation) if model.relation else {}
    # Without its sources' columns the engine cannot list what `select *` returns.
    return {name: columns.get(name) or built.get(name) for name in (columns or built)}


def contract_type(name: str) -> str | None:
    """The contract's spelling of an SQL type, or None for one it has no name for."""
    lowered = name.strip().lower()
    base = re.split(r"[(<]", lowered, maxsplit=1)[0].strip()
    if lowered.startswith("timestamp") and "with time zone" in lowered:
        return "timestamp with time zone"
    base = _SPELLINGS.get(base, base)
    return base if base in _TYPES else None


def _built_columns(relation: str) -> dict[str, str | None]:
    """The columns of the built table, read the way ``phlo query`` reads it."""
    done = subprocess.run(
        [
            *(sys.executable, "-m", "phlo", "query", "--json", "--limit", "1"),
            f"select * from {relation}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        answer: dict[str, Any] = json.loads(done.stdout)
        found = answer["data"]["columns"]
    except (ValueError, KeyError, TypeError):
        return {}
    return {str(column["name"]): contract_type(str(column["type"])) for column in found}


def contract_text(model: str, columns: Mapping[str, str | None]) -> str:
    """The contract as the lines to add to ``phlo.toml``."""
    lines = [f'[model."{model}".contract]', "enforced = true", "", f'[model."{model}".columns]']
    for name, kind in columns.items():
        key = name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)
        lines.append(f'{key} = {{ type = "{kind}" }}' if kind else f"{key} = {{}}")
    return "\n".join(lines) + "\n"


def add_to_workspace(root: Path, text: str) -> Path:
    """Add ``text`` at the end of ``phlo.toml``, and leave the rest as it stands.

    A comment on the last line stays right above it: that is where people write who
    the contract is for.
    """
    path = root / WORKSPACE_MARKER
    before = path.read_text(encoding="utf-8").rstrip()
    gap = "\n" if before.rpartition("\n")[2].startswith("#") else "\n\n"
    after = f"{before}{gap}{text}" if before else text
    tomllib.loads(after)
    path.write_text(after, encoding="utf-8")
    return path
