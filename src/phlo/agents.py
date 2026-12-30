"""What agents may do in a project without a person, as its settings have it now.

phlo-api knows the actions. Here is only what the project says about them, so that the
command line and the API read and write it the same way.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import yaml

from phlo.config.project_file import read_project_document
from phlo.config_schema import AgentLevel, AgentsConfig
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

#: Where the project says nothing.
USUAL: AgentLevel = "ask"


def agent_levels(root: Path) -> dict[str, AgentLevel]:
    """The actions that the project says something about, read afresh.

    Whoever takes a right away must not have to wait until a process starts again.
    """
    try:
        document = read_project_document(root)
        return AgentsConfig.model_validate(document.get("agents") or {}).actions
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise PhloConfigError(
            message="phlo cannot read what agents may do",
            suggestions=["Look at agents: in phlo.yaml"],
        ) from exc


def with_levels(config: Mapping[str, Any], levels: Mapping[str, AgentLevel]) -> dict[str, Any]:
    """The project's settings with these levels. What is as usual is not written down."""
    changed = copy.deepcopy(dict(config))
    kept = {**((changed.get("agents") or {}).get("actions") or {}), **levels}
    kept = {name: level for name, level in sorted(kept.items()) if level != USUAL}
    if kept:
        changed["agents"] = {"actions": kept}
    else:
        changed.pop("agents", None)
    return changed


__all__ = ["USUAL", "agent_levels", "with_levels"]
