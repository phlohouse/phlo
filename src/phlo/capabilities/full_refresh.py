"""Runs that rebuild whole tables instead of adding to them.

The run says so in one tag, which names the assets to rebuild, separated by
commas. An asset that can do it declares ``phlo/full_refresh``
(``phlo.capabilities.asset_roles``) and asks ``is_full_refresh`` when it runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

FULL_REFRESH_RUN_TAG = "phlo/full_refresh_asset"


def full_refresh_tags(keys: Iterable[str]) -> dict[str, str]:
    """Return the run tag that asks for a rebuild of ``keys``."""
    return {FULL_REFRESH_RUN_TAG: ",".join(keys)}


def is_full_refresh(tags: Mapping[str, str], key: str) -> bool:
    """Return whether the run rebuilds the asset ``key`` from scratch.

    Orchestrators that write ``group/name`` for ``group.name`` may use either.
    """
    named = tags.get(FULL_REFRESH_RUN_TAG) or ""
    return _dotted(key) in {_dotted(item.strip()) for item in named.split(",")}


def _dotted(key: str) -> str:
    return key.replace("/", ".")


def full_refresh_parts(
    selected: Collection[str], tags: Mapping[str, str], upstream: Mapping[str, Iterable[str]]
) -> list[tuple[frozenset[str], bool]]:
    """Split assets that build in one call into calls that rebuild and calls that do not.

    For a tool whose full refresh counts for all it builds. The parts are in the
    order to build them, each with whether it is a rebuild. ``upstream`` holds
    what each asset reads, also of assets that are not selected.
    """
    stages: dict[str, int] = {}

    def stage(key: str) -> int:
        if key not in stages:
            stages[key] = 0  # Ends a cycle, which no tool would build anyway.
            read = max((stage(parent) for parent in upstream.get(key, ())), default=0)
            if key in selected and read % 2 != is_full_refresh(tags, key):
                read += 1
            stages[key] = read
        return stages[key]

    parts: dict[int, set[str]] = {}
    for key in selected:
        parts.setdefault(stage(key), set()).add(key)
    return [(frozenset(parts[number]), number % 2 == 1) for number in sorted(parts)]


__all__ = ["FULL_REFRESH_RUN_TAG", "full_refresh_parts", "full_refresh_tags", "is_full_refresh"]
