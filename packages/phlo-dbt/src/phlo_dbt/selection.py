"""Say to dbt exactly which models, seeds and snapshots to build."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any


def node_selectors(nodes: Mapping[str, Any], chosen: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Return a dbt selector for each node in ``chosen`` that selects that node alone.

    That is its name, unless dbt reads the name as more: ``--select orders``
    also means everything in a folder or project called ``orders``, and every
    version of a versioned model. ``nodes`` are all nodes of the manifest.
    """
    answers = Counter(
        name for props in nodes.values() if isinstance(props, Mapping) for name in _answers(props)
    )
    return [
        props["name"] if answers[props["name"]] <= 1 else _exact(props) for props in chosen.values()
    ]


def _fqn(props: Mapping[str, Any]) -> list[str]:
    fqn = props.get("fqn")
    return [str(part) for part in fqn] if isinstance(fqn, list) else []


def _answers(props: Mapping[str, Any]) -> set[str]:
    """Every selector without a method or wildcard that dbt matches to a node."""
    names = {str(props.get("name") or "")}
    fqn = _fqn(props)
    for path in (fqn, fqn[1:]):
        parts = ".".join(path).split(".")
        names.update(".".join(parts[:end]) for end in range(1, len(parts) + 1))
    return names


def _exact(props: Mapping[str, Any]) -> str:
    """Select by place in the project and by file; both only fit one node."""
    path, file = ".".join(_fqn(props)), PurePosixPath(str(props.get("original_file_path") or ""))
    selector = f"fqn:{path},file:{file.name}"
    # dbt splits a selector at a space, and has no way to write one.
    return props["name"] if not path or not file.name or " " in selector else selector
