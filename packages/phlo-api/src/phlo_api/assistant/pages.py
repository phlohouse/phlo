"""The pages of Observatory that the chat can take someone to."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, get_args
from urllib.parse import quote

from anyio import to_thread
from phlo.capabilities.model_providers import ModelTool

from phlo_api.assistant.asking import answer_shape
from phlo_api.assistant.lookups import LookupRefused, Lookups
from phlo_api.capability_pages import has_capability_page
from phlo_api.v1_contract import CapabilityPageName

# A large screen has room for about this many, and Observatory opens as many as it has room for.
_MOST = 12
# Every page by the name that the model gives it, with its name in the menu.
PAGES: Mapping[str, str] = {
    "home": "Home",
    "requests": "Agent requests",
    "tables": "Tables",
    "sources": "Sources",
    "data_products": "Data products",
    "metrics": "Metrics",
    "reports": "Reports",
    "map": "Map",
    "connect": "Connect",
    "query": "Query",
    "notebooks": "Notebooks",
    "models": "Models",
    "changes": "Changes",
    "branches": "Branches",
    "terminal": "Terminal",
    "runs": "All runs",
    "checked_first": "Checked first",
    "incidents": "Incidents",
    "jobs": "Jobs and schedules",
    "logs": "Logs",
    "services": "Services",
    "system_health": "System health",
    "tools": "Tools",
    "upgrades": "Upgrades",
    "backups": "Backups",
    "storage": "Storage",
    "people": "People and access",
    "personal_data": "Personal data",
    "passwords": "Passwords and keys",
    "audit_log": "Audit log",
    "settings": "Settings",
}
# These are there only when something installed fills them.
_OF_A_CAPABILITY = frozenset(get_args(CapabilityPageName))
_OF_A_TABLE = frozenset({"tables", "models", "map"})
# What the address of a page can say about how it opens. No values means any words.
_OF_ONE: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "tables": {
        "tab": ("overview", "data", "columns", "lineage", "history", "checks", "access"),
    },
    "models": {"tab": ("sql", "columns", "checks", "changes")},
    "map": {"reach": ("near", "all")},
}
_OF_ALL: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "tables": {
        "q": (),
        "domain": (),
        "state": ("attention", "ready", "never_loaded", "off"),
        "layer": ("bronze", "silver", "gold"),
        "sort": ("used", "name", "updated"),
    },
    "runs": {
        "range": ("24h", "7d", "30d"),
        "state": ("failed", "worked", "running", "waiting", "cancelled"),
        "domain": (),
        "q": (),
    },
    "logs": {
        "range": ("6h", "24h", "3d"),
        "show": ("unusual", "everything"),
        "domain": (),
        "service": (),
        "q": (),
    },
    "jobs": {"last": ("failed", "worked", "other"), "owner": (), "q": ()},
    "incidents": {"view": ("open", "resolved")},
    "changes": {"show": ("open", "finished")},
    "sources": {"tab": ("connected", "add", "upload", "loads", "retained")},
    "metrics": {"view": ("semantic", "drafts")},
    "query": {"sql": ()},
    "services": {"pick": ()},
    "tools": {"pick": ()},
    "audit_log": {"range": ("week", "all"), "actor": (), "action": ()},
}


def _listed(ways: Mapping[str, Mapping[str, tuple[str, ...]]]) -> str:
    return "; ".join(
        f"{page}: "
        + ", ".join(f"{key}={'|'.join(values) or '...'}" for key, values in keys.items())
        for page, keys in ways.items()
    )


OPEN_PAGE = ModelTool(
    "open_page",
    "Take the person to a page of Observatory, open one beside the page that they are on, or put a "
    "button to it below your answer. Use it when they ask to see or be taken to something, and for "
    "what was just made, such as a new table. When they want to compare things or see several at "
    "once, call it once for each page, the most important one first.",
    answer_shape(
        page={"type": "string", "enum": list(PAGES)},
        of={
            "type": "string",
            "description": "The one thing to open there: schema.table for tables, models and map, "
            "a file's path for notebooks, a name for reports, and an id for runs, changes, incidents and jobs. "
            "Otherwise empty.",
        },
        now={
            "type": "string",
            "enum": ["", "here", "beside"],
            "description": "here takes them there from the page that they are on. beside leaves "
            "that page open, and opens this one next to it. Only when the person asked to see "
            "it. Otherwise empty: they get a button.",
        },
        show={
            "type": "string",
            "description": "How the page opens, as key=value with & between them, or empty. "
            f"With one thing in of: {_listed(_OF_ONE)}. As a whole: {_listed(_OF_ALL)}. "
            "sql goes into the editor and does not run.",
        },
    ),
)


class Pages:
    """The pages that one answer opens or has a button for."""

    def __init__(
        self,
        lookups: Lookups,
        asset_of: Callable[[str], str],
        so_far: Callable[[], Awaitable[None]],
    ) -> None:
        self._lookups, self._asset_of, self._so_far = lookups, asset_of, so_far
        self.found: list[dict[str, Any]] = []

    async def open(self, given: Mapping[str, str]) -> str:
        """Check that the page is there for this person, and hand it to Observatory."""
        page, of = given["page"].strip(), given["of"].strip().strip("`") or None
        if page not in PAGES:
            raise LookupRefused(f"There is no page {page}. There are: {', '.join(PAGES)}.")
        if page in _OF_A_CAPABILITY and not await to_thread.run_sync(has_capability_page, page):
            raise LookupRefused(f"This project has no page {PAGES[page]}.")
        of, title = await self._one(page, of) if of else (None, PAGES[page])
        show = _shown(page, of, given["show"])
        if show:
            title = f"{title}, {'with your SQL' if 'sql' in show else ', '.join(show.values())}"
        where = given["now"].strip().lower()
        now = where in {"here", "beside"}
        # Only one page can take the place of the one that someone is on.
        beside = now and (where == "beside" or any(one["now"] for one in self.found))
        opens = {"page": page, "of": of, "show": show}
        same = next((one for one in self.found if opens.items() <= one.items()), None)
        if same is not None:
            if now and not same["now"]:
                same |= {"now": True, "beside": beside}
        elif len(self.found) >= _MOST:
            raise LookupRefused(f"An answer has room for {_MOST} pages.")
        else:
            self.found.append(opens | {"title": title, "now": now, "beside": beside})
        await self._so_far()
        if now:
            return (
                f"Observatory opens {title} when your answer ends, if there is room for it on the "
                "screen, and otherwise there is a button. What the person has not saved stays "
                "open. Say in a few words what they will see, and not that it is open."
            )
        return f"Below your answer is a button that opens {title}. You need not describe it."

    async def _one(self, page: str, of: str) -> tuple[str, str]:
        """What the page calls it, and what people do. It has to be there."""
        if page in _OF_A_TABLE:
            asset = self._asset_of(of)
            table = await self._lookups.table(asset)
            if page == "models":
                await self._lookups.get(f"transform/models/{quote(asset, safe='/')}/source")
            name = table["relation"] or asset
            return asset, {"tables": name, "models": f"the model of {name}"}.get(
                page, f"{name} on the map"
            )
        plain = quote(of, safe="")
        if page == "runs":
            return (await self._lookups.get(f"runs/{plain}"))["run_id"], f"run {of[:8]}"
        if page == "changes":
            return (await self._lookups.get(f"changes/{plain}"))["id"], f"change {of}"
        if page == "incidents":
            found = await self._lookups.get(f"incidents/{plain}")
            return found["id"], found["title"]
        if page == "jobs":
            return (await self._lookups.get(f"jobs/{plain}"))["id"], f"the job {of}"
        if page == "reports":
            return of, (await self._lookups.get(f"reports/{plain}"))["summary"]["title"]
        if page == "notebooks":
            await self._lookups.get("notebooks/content", path=of)
            return of, of.rsplit("/", 1)[-1]
        raise LookupRefused(f"The page {PAGES[page]} opens as a whole. Leave of empty.")


def _shown(page: str, of: str | None, asked: str) -> dict[str, str]:
    """The tab and the filters that a page opens with. Each has to be one that it knows."""
    ways = (_OF_ONE if of else _OF_ALL).get(page, {})
    shown: dict[str, str] = {}
    # SQL has its own = and &, so it is everything after its name.
    parts = [asked] if asked.strip().startswith("sql=") else asked.split("&")
    for part in filter(str.strip, parts):
        key, _, value = (word.strip() for word in part.partition("="))
        if key not in ways:
            there = ", ".join(ways) or "nothing"
            raise LookupRefused(f"{PAGES[page]} can't open with {key}. It knows: {there}.")
        if not value or (ways[key] and value not in ways[key]):
            raise LookupRefused(f"{key} is one of: {', '.join(ways[key]) or 'any words'}.")
        shown[key] = value
    return shown


__all__ = ["OPEN_PAGE", "PAGES", "Pages"]
