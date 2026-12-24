"""Python versions a phlo project can run on.

A generated project is an application, so it names the versions every default
dependency installs on from wheels; uv then picks a supported interpreter by
itself when the machine's default is newer. phlo itself names the same range,
which does the same for ``uvx --from "phlo @ git+..."``. For a phlo from PyPI, uv
ignores the upper end, so the commands in the docs name a Python
(``uvx --python 3.14``). The other phlo packages stay open-ended (``>=3.12``).

Python 3.15 is not supported yet: pyiceberg, lz4 and clickhouse-driver publish
no 3.15 wheels (they need a C compiler to build), and the orjson releases below
PYSEC-2026-4404, which projects hold back to, have none either (they need Rust).
"""

from __future__ import annotations

OLDEST_SUPPORTED = (3, 12)
NEWEST_SUPPORTED = (3, 14)

# Written out (not built from the tuples) so the API reference can show it;
# tests/cli/test_cli_doctor.py checks the two agree.
PROJECT_REQUIRES_PYTHON = ">=3.12,<3.15"


def supported_range() -> str:
    """Return the supported versions as people write them, e.g. ``3.12 to 3.14``."""
    oldest = ".".join(map(str, OLDEST_SUPPORTED))
    newest = ".".join(map(str, NEWEST_SUPPORTED))
    return f"{oldest} to {newest}"
