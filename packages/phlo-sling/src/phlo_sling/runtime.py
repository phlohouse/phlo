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
import os
import re
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloError, PhloErrorCode

if TYPE_CHECKING:
    from types import ModuleType

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ROWS_WRITTEN = re.compile(r"\b(?:inserted|wrote) ([\d,]+) rows\b")


class SlingRunError(PhloError):
    """Sling exited with an error; the message says what went wrong."""

    def __init__(self, reason: str):
        """Carry Sling's own reason."""
        super().__init__(f"Sling failed: {reason}", PhloErrorCode.INGESTION_FAILED)


def sling_module() -> ModuleType:
    """The ``sling`` package, with anything its first import prints sent to stderr."""
    with contextlib.redirect_stdout(sys.stderr):
        return importlib.import_module("sling")


def sling_binary() -> str:
    """The path of the Sling binary the package found (or downloaded)."""
    with contextlib.redirect_stdout(sys.stderr):
        return str(importlib.import_module("sling.bin").SLING_BIN)


def run_sling(sling: Any) -> int | None:
    """Run a prepared ``Sling`` and return how many rows it says it wrote.

    ``Sling.run`` prints Sling's output to stdout, reports no row count and fails
    with an exit code alone. Here the output goes to stderr as it arrives, so a
    ``--json`` answer stays JSON, and the error carries Sling's own reason.
    Returns ``None`` when Sling named no count, as when the source had no rows.
    """
    rows: int | None = None
    lines: list[str] = []
    with subprocess.Popen(
        sling._build_command(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env={**os.environ, "SLING_PACKAGE": "python"},
        encoding="utf-8",
        errors="replace",
    ) as process:
        for line in process.stdout or ():
            sys.stderr.write(line)
            lines = [*lines[-49:], line]
            if written := _ROWS_WRITTEN.search(_ANSI.sub("", line)):
                rows = (rows or 0) + int(written.group(1).replace(",", ""))
    if process.returncode != 0:
        raise SlingRunError(sling_error_line("".join(lines)))
    return rows


def sling_error_line(output: str) -> str:
    """The line of Sling's output that says what went wrong, without colours or help links."""
    lines = [
        _ANSI.sub("", line).strip(" ~")
        for line in output.splitlines()
        if line.strip() and "sling assist" not in line and "return code" not in line
    ]
    return lines[-1][:300] if lines else ""
