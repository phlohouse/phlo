"""Which columns of which tables have had a label, kept beside the project's state.

A model can name a labelled column differently from today on, or be gone. Its table still
has the old column until someone builds or drops it, and the models do not tell that.
phlo writes the labels down whenever it works out the rules, so the old column stays
hidden.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from phlo.security.labels import Followed
from phlo.write_at_once import write_at_once

LABELS_SEEN = Path(".phlo/labels-seen.json")


@dataclass(frozen=True, eq=False)
class Seen:
    """Labels by table and column. Equal only to itself, to cache by."""

    tables: Mapping[str, Mapping[str, frozenset[str]]] = field(default_factory=dict)


_NOTHING = Seen()
_read: dict[Path, tuple[tuple[int, int], Seen]] = {}


def labels_seen(root: Path) -> Seen:
    """What was written down; the same object while the file stays the same.

    Raises ``ValueError`` when it cannot be read: nobody knows then what to hide.
    """
    path = root / LABELS_SEEN
    try:
        info = path.stat()
    except FileNotFoundError:
        return _NOTHING
    stamp = (info.st_mtime_ns, info.st_size)
    known = _read.get(root)
    if known is not None and known[0] == stamp:
        return known[1]
    try:
        written = json.loads(path.read_text(encoding="utf-8"))
        seen = Seen(
            {
                table: {column: frozenset(labels) for column, labels in columns.items()}
                for table, columns in written.items()
            }
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(
            f"{LABELS_SEEN} is not as phlo wrote it. Take it away, and phlo makes a new one."
        ) from exc
    _read[root] = (stamp, seen)
    return seen


def note_labels(root: Path, followed: Followed) -> None:
    """Write down the labels that columns have from others, beside those of before."""
    seen = {
        table: {column: set(labels) for column, labels in columns.items()}
        for table, columns in labels_seen(root).tables.items()
    }
    for table, columns in followed.tables.items():
        for column, origins in columns.items():
            # What someone said of the column itself counts only while it is written.
            labels = [label for label, origin in origins.items() if origin is not None]
            if labels:
                seen.setdefault(table, {}).setdefault(column, set()).update(labels)
    after = json.dumps(
        {
            table: {column: sorted(labels) for column, labels in sorted(columns.items())}
            for table, columns in sorted(seen.items())
        },
        indent=2,
    )
    path = root / LABELS_SEEN
    if seen and (not path.is_file() or path.read_text(encoding="utf-8") != after + "\n"):
        path.parent.mkdir(exist_ok=True)
        write_at_once(path, after + "\n")


__all__ = ["LABELS_SEEN", "Seen", "labels_seen", "note_labels"]
