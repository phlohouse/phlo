"""How a service presents itself as a tool someone can add to a lakehouse.

A service is a tool only when its ``service.yaml`` has a ``tool:`` block. A package that
runs no service, such as the one for Fivetran, has that block in the registry. The parts a
lakehouse cannot do without, and helpers such as setup jobs, have none, so no page or
command offers to add or remove them on their own.
"""

from __future__ import annotations

from collections.abc import (
    Mapping,  # noqa: TC003  # reason: evaluated by Pydantic when ToolCard is a BaseModel field
)
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, get_args

if TYPE_CHECKING:
    from collections.abc import Iterable

# What someone wants when they look for a tool: to look at data, bring it in, find it,
# share it with programs, or run the lakehouse itself.
ToolGroup = Literal["look", "bring_in", "find", "share", "run"]

_KEYS = {
    "title",
    "does",
    "group",
    "shows",
    "first",
    "first_command",
    "keeps",
    "brings",
    "add_as",
    "opens",
    "no_use_without_containers",
    "needs",
    "no_use_without_needs",
    "only_package",
    "guide",
}


_NOT_TEXTS = {"needs", "only_package", "brings"}


def _all_texts(values: Iterable[Any]) -> bool:
    return all(isinstance(text, str) and text.strip() for text in values)


@dataclass(frozen=True, slots=True)
class ToolCard:
    """What people read before they add or remove a tool."""

    title: str
    # One sentence, for someone who does not know the product by name.
    does: str
    group: ToolGroup
    # What someone sees in Observatory or the browser once it is in, also when that is nothing.
    shows: str | None = None
    # What someone has to do before it is of any use. Without this, it works by itself.
    first: str | None = None
    # The one command that does it, if there is one.
    first_command: str | None = None
    # What is still there after the tool is removed.
    keeps: str | None = None
    # The tools it is of little use without, such as Prometheus for Grafana. Their packages
    # come into the project with it; a service also names them in ``depends_on``.
    brings: tuple[str, ...] = ()
    # What to type after ``phlo services add``, when that is not the service's own name.
    add_as: str | None = None
    # Where people use it: the container port of its web page, or a page of Observatory
    # such as "/notebooks". Without one, it works in the background.
    opens: str | None = None
    # Why it is no use in a lakehouse whose own services run without containers. A tool that
    # leaves this out runs in a container there, beside them.
    no_use_without_containers: str | None = None
    # The providers it cannot work without, such as {"query_engine": "trino"}. A lakehouse
    # that picks others is not offered the tool, and reads which stacks have them.
    needs: Mapping[str, str] = field(default_factory=dict)
    # Why it is no use in a lakehouse without those providers.
    no_use_without_needs: str | None = None
    # Nothing runs for it: adding it gives the project its package, whose work the pipelines
    # do. Such a card is in the registry, since there is no service to describe.
    only_package: bool = False
    # The address of the page that says how to use it.
    guide: str | None = None

    @property
    def page(self) -> str | None:
        """The page of Observatory that shows the tool, for one that has no web page itself."""
        return self.opens if self.opens and self.opens.startswith("/") else None

    @property
    def web_page(self) -> bool:
        """Whether the tool has a web page of its own."""
        return self.opens is not None and self.opens.isdigit()

    @classmethod
    def parse(cls, owner: str, value: Any) -> ToolCard | None:
        """Read a ``tool:`` block, or None for a service without one."""
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) - _KEYS:
            raise ValueError(f"{owner}: tool takes only {', '.join(sorted(_KEYS))}")
        needs = value.get("needs", {})
        if not isinstance(needs, dict) or not _all_texts([*needs, *needs.values()]):
            raise ValueError(f"{owner}: tool.needs is a provider for each capability")
        brings = value.get("brings", [])
        if not isinstance(brings, list) or not _all_texts(brings):
            raise ValueError(f"{owner}: tool.brings is a list of tools")
        if not _all_texts(text for key, text in value.items() if key not in _NOT_TEXTS):
            raise ValueError(f"{owner}: every part of tool is a text")
        if not isinstance(value.get("only_package", False), bool):
            raise ValueError(f"{owner}: tool.only_package is true or false")
        if not value.get("guide", "https://").startswith("https://"):
            raise ValueError(f"{owner}: tool.guide is an address that starts with https://")
        if missing := {"title", "does", "group"} - set(value):
            raise ValueError(f"{owner}: tool lacks {', '.join(sorted(missing))}")
        if value["group"] not in get_args(ToolGroup):
            raise ValueError(f"{owner}: tool.group is one of {', '.join(get_args(ToolGroup))}")
        if not value.get("first_command", "phlo ").startswith("phlo "):
            raise ValueError(f"{owner}: tool.first_command is a phlo command")
        opens = value.get("opens", "/")
        if not opens.startswith("/") and not opens.isdigit():
            raise ValueError(f"{owner}: tool.opens is a port or a page such as /notebooks")
        texts: dict[str, Any] = {**value, "brings": tuple(brings)}
        return cls(**texts)
