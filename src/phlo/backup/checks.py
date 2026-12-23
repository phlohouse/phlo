"""Remember which backup sets were read back, when, and whether they were whole.

A set is only as good as its last check, and checking reads every byte, so the
answer is kept next to the sets, in ``.phlo/backups/checked.json``.
"""

from __future__ import annotations

import contextlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phlo.backup import engine
from phlo.backup.engine import DEFAULT_DIR, VerifyResult

_FILE = "checked.json"


def check_backup(project_dir: Path, set_dir: Path) -> VerifyResult:
    """Read a set back against its manifest and remember the answer."""
    result = engine.verify_backup(set_dir)
    root = Path(project_dir).resolve() / DEFAULT_DIR
    if result.path.parent == root:
        known = {
            name: check
            for name, check in read_checks(project_dir).items()
            if (root / name).is_dir()
        }
        known[result.path.name] = {
            "at": datetime.now(UTC).isoformat(),
            "ok": result.ok,
            "problems": list(result.problems[:5]),
        }
        temporary = root / f".{_FILE}.{os.getpid()}"
        temporary.write_text(json.dumps(known, indent=2) + "\n", encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(root / _FILE)
    return result


def read_checks(project_dir: Path) -> dict[str, dict[str, Any]]:
    """The last check of each set, by backup id."""
    with contextlib.suppress(OSError, ValueError):
        found = json.loads((Path(project_dir) / DEFAULT_DIR / _FILE).read_text("utf-8"))
        if isinstance(found, dict):
            return found
    return {}
