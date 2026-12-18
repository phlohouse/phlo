"""Load the Sling package without letting its binary download write to stdout.

The ``sling`` package finds its Go binary when it is first imported and, when
the binary is not cached for the current user yet, downloads it and prints
"Downloading sling binary ..." to stdout. A command that answers with
``--json`` (``phlo exports deliver --json`` run in a container that has not
used Sling yet, say) would then print that line before its JSON. Every
import of ``sling`` in this package goes through :func:`sling_module`, which
sends that message to stderr instead.
"""

from __future__ import annotations

import contextlib
import importlib
import sys
from types import ModuleType


def sling_module() -> ModuleType:
    """The ``sling`` package, with anything its first import prints sent to stderr."""
    with contextlib.redirect_stdout(sys.stderr):
        return importlib.import_module("sling")


def sling_binary() -> str:
    """The path of the Sling binary the package found (or downloaded)."""
    with contextlib.redirect_stdout(sys.stderr):
        return str(importlib.import_module("sling.bin").SLING_BIN)
