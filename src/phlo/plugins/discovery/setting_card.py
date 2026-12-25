"""How a setting of ``phlo.yaml`` presents itself to someone who does not know the file.

A package lists the settings people choose between in the ``settings:`` block of its
``service.yaml``. They show in ``phlo settings`` and in Observatory while the project runs
that service, so no page has to know a service by name.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

# What a setting is about: how pipelines run, how changes go live, what alerts say,
# questions and notebooks, the model that helps, this computer, or security.
SettingGroup = Literal["runs", "changes", "alerts", "ask", "assistant", "machine", "security"]

_KEY = re.compile(r"[a-z][a-z0-9_-]*(\.[A-Za-z][A-Za-z0-9_-]*)+")
_NEEDED = {"key", "title", "group", "default"}
_PARTS = _NEEDED | {"does", "choices", "needs", "read_by", "containers", "at_least"}


@dataclass(frozen=True, slots=True)
class SettingChoice:
    """One answer: what ``phlo.yaml`` says for it, and how a person reads it."""

    value: Any
    label: str


@dataclass(frozen=True, slots=True)
class SettingCard:
    """One setting, and the answers someone chooses between."""

    # Where it is in phlo.yaml, such as ``wap.enabled``.
    key: str
    title: str
    group: SettingGroup
    # What phlo does when the file says nothing.
    default: Any
    # Without any, someone types the answer.
    choices: tuple[SettingChoice, ...]
    # One sentence, where the title is not enough.
    does: str = ""
    # The key of a setting that has to be on first.
    needs: str | None = None
    # Services that read phlo.yaml themselves when they start, so they start again with it.
    # ``orchestrator`` is whichever one the project runs.
    read_by: tuple[str, ...] = ()
    # Means nothing in a project that runs without containers.
    containers: bool = False
    # The lowest number it takes, where the answer is a number.
    at_least: int | None = None
    # Set when the key holds a list of names, and this setting is one of them.
    member: str | None = None
    # It gives pages more power over this computer, so a page that others can open cannot turn it on.
    from_here_only: bool = False
    # Another setting, and the answers to it with which this one means something.
    only_when: tuple[str, tuple[Any, ...]] | None = None

    @property
    def name(self) -> str:
        """What to call it on a command line."""
        return f"{self.key}.{self.member}" if self.member else self.key

    @classmethod
    def parse_all(cls, owner: str, value: Any) -> tuple[SettingCard, ...]:
        """Read a ``settings:`` block; none for a service without one."""
        if value is None:
            return ()
        if not isinstance(value, list):
            raise ValueError(f"{owner}: settings is a list")
        return tuple(cls._parse(owner, item) for item in value)

    @classmethod
    def _parse(cls, owner: str, value: Any) -> SettingCard:
        if not isinstance(value, Mapping) or set(value) - _PARTS:
            raise ValueError(f"{owner}: a setting takes only {', '.join(sorted(_PARTS))}")
        if missing := _NEEDED - set(value):
            raise ValueError(f"{owner}: a setting lacks {', '.join(sorted(missing))}")
        key = value["key"]
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError(f"{owner}: {key!r} is not a key of phlo.yaml such as trino.audit_log")
        if value["group"] not in get_args(SettingGroup):
            raise ValueError(f"{owner}: {key}: group is one of {', '.join(get_args(SettingGroup))}")
        choices = _choices(f"{owner}: {key}", value.get("choices"), value["default"])
        at_least = value.get("at_least")
        if at_least is not None and not (type(at_least) is int and type(value["default"]) is int):
            raise ValueError(f"{owner}: {key}: at_least is for a setting that is a whole number")
        return cls(
            key=key,
            title=str(value["title"]),
            group=value["group"],
            default=value["default"],
            choices=choices,
            does=str(value.get("does") or ""),
            needs=value.get("needs"),
            read_by=tuple(value.get("read_by") or ()),
            containers=bool(value.get("containers", False)),
            at_least=at_least,
        )


SWITCH = (SettingChoice(False, "Off"), SettingChoice(True, "On"))


def _choices(where: str, listed: Any, default: Any) -> tuple[SettingChoice, ...]:
    if listed is None:
        if not isinstance(default, bool):
            raise ValueError(f"{where} needs choices, because it is not on or off")
        return SWITCH
    if not isinstance(listed, list) or any(
        not isinstance(item, Mapping) or set(item) != {"value", "label"} for item in listed
    ):
        raise ValueError(f"{where}: each choice has a value and a label")
    choices = tuple(SettingChoice(item["value"], str(item["label"])) for item in listed)
    if not has_value(choices, default):
        raise ValueError(f"{where}: the default is not one of the choices")
    return choices


def has_value(choices: Iterable[SettingChoice], value: Any) -> bool:
    """Whether one of the answers is exactly this; ``True`` is not ``1``."""
    return any(same(choice.value, value) for choice in choices)


def same(one: Any, other: Any) -> bool:
    """Equal, and of the same kind."""
    return type(one) is type(other) and one == other
