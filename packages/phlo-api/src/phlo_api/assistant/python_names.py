"""Says what a Python name of phlo is, such as ``phlo.ingest.dlt``: how it is called and what for.

It runs as a program of its own (``python -m phlo_api.assistant.python_names NAME``), since
every package that a name loads would stay in the API's memory.
"""

from __future__ import annotations

import importlib
import inspect
import sys
from types import ModuleType
from typing import Any


def about(name: str) -> str:
    """What ``name`` is, in words. Raises AttributeError when phlo has no such name."""
    first, *rest = name.split(".")
    found: Any = importlib.import_module(first)
    for number, part in enumerate(rest):
        found = _part(".".join([first, *rest[:number]]), found, part)
    told = inspect.getdoc(found) or "It says nothing about itself."
    if isinstance(found, ModuleType):
        return f"{name}: {told}\n\nIt has:\n" + "\n".join(_inside(name, found))
    if callable(found):
        return f"{name}{inspect.signature(found)}\n\n{told}"
    return f"{name} is {found!r}."


def _part(path: str, found: Any, part: str) -> Any:
    if part.startswith("_"):
        raise AttributeError(part)
    if path == "phlo.ingest" and part in found.providers():
        # The name itself only hands on to this one, and does not say what it takes.
        return found.provider(part)
    return getattr(found, part)


def _inside(path: str, module: ModuleType) -> list[str]:
    names = list(getattr(module, "__all__", ()))
    if path == "phlo.ingest":
        names = sorted({*names, *module.providers()} - {"provider", "providers"})
    lines = []
    for name in names:
        if name.startswith(("_", "clear_", "get_")):
            continue
        try:
            told = inspect.getdoc(_part(path, module, name)) or ""
        except (AttributeError, ImportError):
            continue
        lines.append(f"- {path}.{name}: {told.split('.')[0].splitlines()[0] if told else ''}")
    return lines


if __name__ == "__main__":
    try:
        print(about(sys.argv[1]))
    except (AttributeError, ImportError) as exc:
        sys.exit(str(exc))
