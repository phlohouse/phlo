"""The pages of Observatory that the chat can take someone to."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import quote

from phlo.capabilities.model_providers import ModelTool

from phlo_api.assistant.asking import answer_shape
from phlo_api.assistant.lookups import LookupRefused, Lookups

_MOST = 3
_YES = {"yes", "true", "1"}
# Every page by the name that the model gives it, with its name in the menu.
PAGES: Mapping[str, str] = {
    "home": "Home",
    "requests": "Agent requests",
    "tables": "Tables",
    "sources": "Sources",
    "data_products": "Data products",
    "metrics": "Metrics",
    "map": "Map",
    "connect": "Connect",
    "query": "Query",
    "notebooks": "Notebooks",
    "models": "Models",
    "changes": "Changes",
    "branches": "Branches",
    "terminal": "Terminal",
    "runs": "All runs",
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
_OF_A_TABLE = frozenset({"tables", "models", "map"})

OPEN_PAGE = ModelTool(
    "open_page",
    "Take the person to a page of Observatory, or put a button to it below your answer. Use it "
    "when they ask to see or be taken to something, and for what was just made, such as a new "
    "table.",
    answer_shape(
        page={"type": "string", "enum": list(PAGES)},
        of={
            "type": "string",
            "description": "The one thing to open there: schema.table for tables, models and map, "
            "a file's path for notebooks, and an id for runs, changes, incidents and jobs. "
            "Otherwise empty.",
        },
        now={
            "type": "string",
            "description": "yes only when the person asked to be taken there. Otherwise empty: "
            "they get a button.",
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
        of, title = await self._one(page, of) if of else (None, PAGES[page])
        # Only one page can be in front of someone.
        now = given["now"].strip().lower() in _YES and not any(one["now"] for one in self.found)
        same = next((one for one in self.found if (one["page"], one["of"]) == (page, of)), None)
        if same is not None:
            same["now"] = same["now"] or now
        elif len(self.found) >= _MOST:
            raise LookupRefused(f"An answer has room for {_MOST} pages.")
        else:
            self.found.append({"page": page, "of": of, "title": title, "now": now})
        await self._so_far()
        if now:
            return (
                f"Observatory opens {title} when your answer ends. When the person has something "
                "unsaved where they are, it stays there and they get a button. Say in a few words "
                "what they will see, and not that it is open."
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
        if page == "notebooks":
            await self._lookups.get("notebooks/content", path=of)
            return of, of.rsplit("/", 1)[-1]
        raise LookupRefused(f"The page {PAGES[page]} opens as a whole. Leave of empty.")


__all__ = ["OPEN_PAGE", "PAGES", "Pages"]
