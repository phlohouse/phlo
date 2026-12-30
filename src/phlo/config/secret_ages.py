"""When each of the project's secrets last got a new value.

``.phlo/state/secret-ages.json`` holds a time for every secret that phlo wrote since
it keeps this record: names and times, never a value. A secret from before has none,
and phlo says so instead of guessing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

RECORD = Path("state") / "secret-ages.json"


def secret_ages(phlo_dir: Path) -> dict[str, str]:
    """The time each secret changed, as ISO 8601; without those nobody recorded."""
    try:
        held = json.loads((phlo_dir / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(held, dict):
        return {}
    return {str(name): at for name, at in held.items() if isinstance(at, str)}


def set_secret_ages(phlo_dir: Path, changes: Mapping[str, str | None]) -> None:
    """Record these times; None forgets one."""
    before = secret_ages(phlo_dir)
    after = {name: at for name, at in {**before, **changes}.items() if at is not None}
    if after == before:
        return
    path = phlo_dir / RECORD
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(after, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
