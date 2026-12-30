"""What image builds must not read from ``.phlo``.

Image builds use ``.phlo`` as their context and copy all of it into their first stage,
so whatever is not listed in ``.phlo/.dockerignore`` is sent to the container runtime.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

# The project's data, credentials and records. A lakehouse or a database kept in the project
# can be many gigabytes, and no image needs any of it.
PROJECT_DATA = (
    "audit",
    "dbos",
    "duckdb",
    "ducklake",
    "exports",
    "logs",
    "native-logs",
    "notebook-git",
    "notebook-outputs",
    "notebook-runs",
    "observatory",
    "postgres",
    "query-preview",
    "report-saves",
    "reports",
    "run-evidence.sqlite*",
    "runs",
    "secrets",
    "state",
    "transform",
    "tries",
    "uploads",
    "volumes",
    "wap-exports",
    "wap-queue",
)


def keep_out_of_builds(phlo_dir: Path, owner: str, paths: Iterable[str]) -> None:
    """Exclude ``paths`` below ``.phlo`` from image builds; repeating it replaces them.

    ``owner`` names the block of lines, so the user's own lines and other blocks stay.
    """
    begin, end = f"# phlo {owner}: begin generated", f"# phlo {owner}: end generated"
    block = "\n".join([begin, *paths, end]) + "\n"
    target = phlo_dir / ".dockerignore"
    try:
        current = target.read_text(encoding="utf-8")
    except OSError:
        current = ""
    pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", re.DOTALL)
    kept = pattern.sub("", current)
    if kept and not kept.endswith("\n"):
        kept += "\n"
    target.write_text(kept + block, encoding="utf-8")
