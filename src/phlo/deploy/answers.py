"""How a module that ``phlo deploy`` runs elsewhere answers: JSON on its last line.

Whatever else ends up on standard output, such as a library's own messages,
comes before it. What went wrong is an answer too, so that the person reads the
error and not a traceback of it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


def answer(work: Callable[[], Mapping[str, Any]]) -> int:
    """Print what ``work`` returns, or the error it raised, and return the exit code."""
    try:
        said = dict(work())
    except Exception as exc:  # noqa: BLE001  # reason: whatever is wrong is the answer
        said = {"error": str(exc) or type(exc).__name__}
    print(json.dumps(said), flush=True)
    return 0


def last_json(output: str) -> dict[str, Any]:
    """Read such an answer from everything the module printed."""
    lines = output.strip().splitlines()
    said = json.loads(lines[-1]) if lines else None
    if not isinstance(said, dict):
        raise ValueError("the command gave no answer")
    return said
