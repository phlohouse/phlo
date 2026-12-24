"""Setuptools, plus Node.js when a wheel still has to get its web server built.

Only a wheel needs it: a source distribution carries the web sources, and an editable
install runs the development server from them.
"""

from __future__ import annotations

from pathlib import Path

from setuptools import build_meta
from setuptools.build_meta import *  # noqa: F403  # reason: the backend is setuptools but for one hook

PACKAGE = Path(__file__).parent / "src" / "phlo_observatory"
SERVER = Path(".output", "server", "index.mjs")
NODE = "nodejs-wheel-binaries>=24.19,<25"


def get_requires_for_build_wheel(config_settings: dict | None = None) -> list[str]:
    """What building a wheel needs besides ``build-system.requires``."""
    needs = build_meta.get_requires_for_build_wheel(config_settings)
    return needs if (PACKAGE / SERVER).is_file() else [*needs, NODE]
