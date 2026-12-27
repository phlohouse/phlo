"""Whether an action runs at once, waits for a person, or is refused."""

from __future__ import annotations

from pathlib import Path

from phlo.agents import USUAL, agent_levels
from phlo.config_schema import AgentLevel
from phlo.exceptions import PhloConfigError

from phlo_api.actions.catalogue import Action
from phlo_api.errors import BackendUnavailableError


def project_levels(root: Path) -> dict[str, AgentLevel]:
    """What the project says, or an error: not knowing is no permission."""
    try:
        return agent_levels(root)
    except PhloConfigError as exc:
        raise BackendUnavailableError(f"{exc.message}, so nothing was done.") from exc


def may_be_auto(action: Action) -> bool:
    """Whether the project can have it run without a person."""
    return not action.always_asks and not action.secrets


def level_of(action: Action, levels: dict[str, AgentLevel]) -> AgentLevel:
    """What happens when an agent asks for it."""
    level = levels.get(action.name, USUAL)
    if level == "auto" and not may_be_auto(action):
        return "ask"
    return level
