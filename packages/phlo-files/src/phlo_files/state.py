"""What a files source has already loaded, kept beside the project.

Each source keeps two small JSON files under ``.phlo/state/files/``: what
its catalogue last recorded for every file (fingerprint, version, status)
and which file versions its content table already holds. A run reads them
to load only what changed and writes them only after its table write
succeeded, so a failed run is tried again in full.

The state of a write-audit-publish run counts only once that run is published.

The state is a shortcut, never the record: the tables are. Losing it is repaired by a
full refresh, which reads every file again.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

STATE_VERSION = 1


def state_dir(root: Path) -> Path:
    """Return the folder that holds every files source's state."""
    return root / ".phlo" / "state" / "files"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


class StateFile:
    """One JSON state document, replaced atomically on every save."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def for_source(cls, root: Path, source: str, part: str) -> StateFile:
        """Return the state file of one part (``catalogue`` or ``content``) of a source."""
        return cls(state_dir(root) / f"{_safe(source)}.{part}.json")

    def load(self) -> dict[str, Any]:
        """Return the saved entries, or none when nothing was saved yet."""
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(payload, dict) or payload.get("version") != STATE_VERSION:
            return {}
        entries = payload.get("entries")
        return entries if isinstance(entries, dict) else {}

    def save(self, entries: dict[str, Any]) -> None:
        """Write the entries atomically, so a crash never leaves half a file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": STATE_VERSION, "entries": entries}, sort_keys=True)
        handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".tmp-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
            Path(temporary).replace(self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
