"""Write a model's contract into a file in ``contracts/``, from the columns it has now.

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
from typing import TYPE_CHECKING, Any

import sqlglot
from phlo.cli.output import user_error
from phlo.config.workspace_files import CONTRACTS, read_workspace_document, workspace_file_names
from sqlglot import exp
from sqlglot.errors import SqlglotError

from phlo_transform.binary import run_json

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from phlo_transform.settings import TransformSettings
    from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

# How the engine spells a type in a contract; it reads any other name as unknown.
_TYPES = frozenset(
    {
        *("boolean", "tinyint", "smallint", "integer", "bigint", "real", "double", "decimal"),
        *("varchar", "varbinary", "date", "time", "timestamp", "array", "map", "row"),
    }
)
_SPELLINGS = {"int": "integer", "numeric": "decimal", "char": "varchar", "string": "varchar"}


def existing_columns(root: Path, model: str) -> list[str]:
    """The columns that a file of the workspace already lists for ``model``."""
    document = read_workspace_document(root)
    entries = document.get("model")
    # The engine reads the name with its dots or with underscores for them.
    found: list[str] = []
    for name in (model, model.replace(".", "_")):
        entry = entries.get(name) if isinstance(entries, dict) else None
        if isinstance(entry, dict):
            found += [*(entry.get("columns") or {})]
            if "contract" in entry and not found:
                file = root / contract_file(root, model)
                raise user_error(
                    f"{file} already has a contract for {model}, without columns",
                    details=["Take its `contract` line out first"],
                )
    return found


def contract_file(root: Path, model: str) -> str:
    """The file that ``model`` has its contract in, or the one that a new contract goes to."""
    keys = {model, model.replace(".", "_")}
    for name in workspace_file_names(root):
        entries = tomllib.loads((root / name).read_text(encoding="utf-8")).get("model")
        if isinstance(entries, dict) and keys.intersection(entries):
            return name
    return f"{CONTRACTS}/{model}.toml"


def model_columns(
    workspace: TransformWorkspace, model: WorkspaceModel, settings: TransformSettings
) -> dict[str, str | None]:
    """Each column of ``model`` with its type, None where nothing tells it."""
    report, invocation = run_json(
        workspace.binary, ["explain", model.name], settings=settings, root=workspace.root
    )
    if report is None:
        raise user_error(f"the engine could not explain {model.name}: {invocation.stderr.strip()}")
    detail = report["model"]["model"]
    compiled = detail["columns"]
    columns = {str(column["name"]): contract_type(column["data_type"]) for column in compiled}
    # Without its sources' columns the engine cannot list what `select *` returns.
    partial = not columns or (bool(detail.get("limitations")) and _has_star(detail.get("sql")))
    if not partial and all(columns.values()):
        return columns
    built = _built_columns(model.relation) if model.relation else {}
    return {name: columns.get(name) or built.get(name) for name in (built if partial else columns)}


def _has_star(sql: str | None) -> bool:
    """Whether a query has `*` or `t.*` in a select list."""
    try:
        query = sqlglot.parse_one(sql or "")
    except SqlglotError:
        return False
    return any(not isinstance(star.parent, exp.Func) for star in query.find_all(exp.Star))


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
    """The contract as the lines of a file."""
    lines = [f'[model."{model}".contract]', "enforced = true", "", f'[model."{model}".columns]']
    for name, kind in columns.items():
        key = name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)
        lines.append(f'{key} = {{ type = "{kind}" }}' if kind else f"{key} = {{}}")
    return "\n".join(lines) + "\n"


def add_contract(root: Path, model: str, text: str) -> Path:
    """Write the contract to the model's file in ``contracts/``.

    Whoever already wrote there who the contract is for keeps that comment, right above it.
    """
    path = root / contract_file(root, model)
    before = path.read_text(encoding="utf-8").rstrip() if path.is_file() else ""
    gap = "\n" if before.rpartition("\n")[2].startswith("#") else "\n\n"
    after = f"{before}{gap}{text}" if before else text
    tomllib.loads(after)
    path.parent.mkdir(exist_ok=True)
    path.write_text(after, encoding="utf-8")
    return path
