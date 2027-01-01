"""The web page that a service has of its own, for the links that lead people to it.

A service says so in the ``web_page:`` block of its ``service.yaml``. For one that is a tool,
its card says the title, the port and what to do first, so the block only holds the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from phlo.plugins.discovery.tool_card import ToolCard

_KEYS = {"title", "port", "path", "first", "password", "public_url", "inside", "browser_only"}


@dataclass(frozen=True, slots=True)
class WebPage:
    """Where a service shows people something in the browser."""

    title: str
    # The container port.
    port: int
    path: str = "/"
    # What someone has to do before it is of any use, such as signing in.
    first: str | None = None
    # The secret that signs someone in there.
    password: str | None = None
    # The setting with its address, for a project that gives it one of its own.
    public_url: str | None = None
    # Whether it lets a page of Observatory show it. Many tools refuse that.
    inside: bool = False
    # True when only browsers use this port (no host CLI/API clients call it directly).
    browser_only: bool = False

    @classmethod
    def parse(cls, owner: str, value: Any, tool: ToolCard | None) -> WebPage | None:
        """Read a ``web_page:`` block, with what the service's card says already."""
        shown_by_card = tool is not None and tool.web_page
        if value is None and not shown_by_card:
            return None
        if value is None:
            value = {}
        if not isinstance(value, dict) or set(value) - _KEYS:
            raise ValueError(f"{owner}: web_page takes only {', '.join(sorted(_KEYS))}")
        given: dict[str, Any] = dict(value)
        if tool is not None and tool.web_page:
            if doubled := {"title", "port", "first"} & set(given):
                raise ValueError(f"{owner}: tool already says web_page.{min(doubled)}")
            given = {"title": tool.title, "port": int(tool.opens or 0), "first": tool.first} | given
        if missing := {"title", "port"} - set(given):
            raise ValueError(f"{owner}: web_page lacks {', '.join(sorted(missing))}")
        port = given["port"]
        inside = given.get("inside", False)
        browser_only = given.get("browser_only", False)
        if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
            raise ValueError(f"{owner}: web_page.port is the container port of the page")
        if not isinstance(inside, bool):
            raise ValueError(f"{owner}: web_page.inside is true or false")
        if not isinstance(browser_only, bool):
            raise ValueError(f"{owner}: web_page.browser_only is true or false")
        texts = [
            text for key, text in given.items() if key not in {"port", "inside", "browser_only"}
        ]
        if not all(text is None or (isinstance(text, str) and text.strip()) for text in texts):
            raise ValueError(f"{owner}: every other part of web_page is a text")
        if not given.get("path", "/").startswith("/"):
            raise ValueError(f"{owner}: web_page.path starts with /")
        return cls(**given)
