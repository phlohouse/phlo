"""What phlo does by itself about problems: Flo looks into them, and issues are made and closed.

These have no time of day: they start when something is wrong for a while, or when it is over.
The API sees that, so the API does them (``phlo_api.problems.by_itself``) and notes here how
the last one went. Pages and commands list them after the jobs that have a time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from phlo.config_schema import ProjectConfig, UpkeepConfig
from phlo.hostjobs.store import write_private

_WENT = Path(".phlo") / "state" / "upkeep" / "watches.json"


@dataclass(frozen=True, slots=True)
class Watch:
    """One thing that phlo does when a problem gives it reason to."""

    name: str
    title: str
    about: str
    # When it does it, in words. None while it is off.
    when: Callable[[UpkeepConfig], str | None]

    @property
    def setting(self) -> str:
        """Its key under ``upkeep`` in phlo.yaml."""
        return self.name.replace("-", "_")


class Went(BaseModel):
    """How the last one went."""

    at: datetime
    worked: bool
    said: str
    problem_id: str | None = None


class _All(BaseModel):
    went: dict[str, Went] = {}


def _looks(config: UpkeepConfig) -> str | None:
    if (now := config.look_into) is None:
        return None
    after = _span(now.after_minutes, "minute")
    return f"{after} after a problem starts"


def _makes(config: UpkeepConfig) -> str | None:
    if (now := config.make_issues) is None:
        return None
    return f"{_span(now.after_hours, 'hour')} after a problem starts, when nobody took it"


def _span(number: int, unit: str) -> str:
    if unit == "minute" and number and number % 60 == 0:
        return _span(number // 60, "hour")
    return f"{number} {unit}{'' if number == 1 else 's'}" if number else "Right"


WATCHES: tuple[Watch, ...] = (
    Watch(
        "look-into",
        "Look into new problems",
        "Flo finds out what each new problem is, once, and offers what would put it right. "
        "It changes nothing and sees no rows.",
        _looks,
    ),
    Watch(
        "make-issues",
        "Make issues",
        "Makes an issue in GitHub or Jira about a problem that nobody took. It names the "
        "tables and times, and has no error text and no rows.",
        _makes,
    ),
    Watch(
        "close-issues",
        "Close issues",
        "Closes the issues that phlo made by itself once their problem is over, and says why.",
        lambda config: "When the problem is over" if config.close_issues else None,
    ),
)


def find_watch(name: str) -> Watch | None:
    """The one with this name."""
    return next((watch for watch in WATCHES if watch.name == name), None)


def note(root: Path, name: str, said: str, *, worked: bool, problem_id: str | None = None) -> None:
    """Keep how one went. Only the API does these, so nothing else writes here."""
    kept = _read(root)
    kept.went[name] = Went(at=datetime.now(UTC), worked=worked, said=said, problem_id=problem_id)
    write_private(root / _WENT, kept.model_dump_json(indent=2))


def _read(root: Path) -> _All:
    try:
        return _All.model_validate_json((root / _WENT).read_text("utf-8"))
    except (OSError, ValidationError):
        return _All()


def overview(root: Path, config: ProjectConfig) -> list[dict[str, Any]]:
    """Each of them: whether it is on, with what settings, and how the last one went."""
    went = _read(root).went
    found = []
    for watch in WATCHES:
        settings = getattr(config.upkeep, watch.setting)
        last = went.get(watch.name)
        found.append(
            {
                "name": watch.name,
                "title": watch.title,
                "about": watch.about,
                "when": watch.when(config.upkeep),
                "settings": settings.model_dump() if isinstance(settings, BaseModel) else None,
                "lacks": _lacks(watch, config),
                "last": last.model_dump() if last else None,
            }
        )
    return found


def _lacks(watch: Watch, config: ProjectConfig) -> Literal["assistant", "make-issues"] | None:
    """What has to be on too before it does anything."""
    if watch.name == "look-into" and not config.assistant.enabled:
        return "assistant"
    if watch.name == "close-issues" and config.upkeep.make_issues is None:
        return "make-issues"
    return None
