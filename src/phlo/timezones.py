"""The names of time zones that ``phlo.yaml`` takes."""

from __future__ import annotations

import difflib
from functools import cache
from importlib import resources


@cache
def timezone_names() -> tuple[str, ...]:
    """Every name in the time zone database that phlo installs, so all machines agree."""
    return tuple(resources.files("tzdata").joinpath("zones").read_text("utf-8").split())


def check_timezone(name: str) -> str:
    """Return ``name``, or raise ValueError with the names that look like it."""
    if name == "UTC" or name in timezone_names():
        return name
    by_lower = {known.lower(): known for known in timezone_names()}
    near = [by_lower[match] for match in difflib.get_close_matches(name.lower(), by_lower, n=3)]
    hint = f"; did you mean {' or '.join(near)}?" if near else ", such as Europe/Paris"
    raise ValueError(f"{name!r} is not the name of a time zone{hint}")
