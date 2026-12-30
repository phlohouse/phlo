"""Snowflake as a phlo query engine.

The engine talks to Snowflake through its SQL API with a programmatic access
token or key-pair authentication, answers queries and previews for shared
code (the Observatory, quality checks), and describes its session so tools
that run their own SQL, such as phlo-transform, build models in Snowflake.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_snowflake.engine import SnowflakeQueryEngine

_EXPORTS: dict[str, tuple[str, str]] = {
    "SnowflakeQueryEngine": ("phlo_snowflake.engine", "SnowflakeQueryEngine"),
}

__version__ = version("phlo-snowflake")

__all__ = [
    "SnowflakeQueryEngine",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
