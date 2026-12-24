"""What an export says about itself: its files, what they hold, where they go and how that went.

An export is an asset like a table is, but it writes files that leave the lakehouse.
It has no columns, rows or checks to show. Which assets are exports is read from what they
declare (``phlo/export_outputs``), and never guessed from a name.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from phlo.exports import held_export
from pydantic import Field

from phlo_api.errors import BadGatewayError
from phlo_api.v1_contract import WireModel

OUTPUTS = "phlo/export_outputs"
KEPT_IN = "phlo/export_destination"
DELIVER_TO = "phlo/export_deliver_to"
MANIFEST = "phlo/export_manifest"
DELIVERIES = "phlo/export_deliveries"
HELD = "phlo/export_held_until_published"

# never: it has not been written yet. written: it is in the project, and was not sent to every
# place that it goes to now, if there is any. delivered: each of those places took it.
# waiting: it is written, and goes out once the data of its run is approved.
# failed: the data of its run was published, and a place did not take the file.
ExportState = Literal["never", "written", "delivered", "waiting", "failed", "unknown"]


class ExportedFile(WireModel):
    name: str
    path: str
    size_bytes: int | None = Field(default=None, ge=0)


class ExportSource(WireModel):
    """What the files are made from: a table, or an asset whose table is not named."""

    relation: str | None
    asset_id: str | None


class ExportGoesTo(WireModel):
    """A place it is sent to, as ``phlo.yaml`` names it."""

    name: str
    # Which kind of destination took it, and where it put it. Not known before the first time.
    kind: str | None = None
    location: str | None = None
    # Why it did not take the last one.
    error: str | None = None


class Exported(WireModel):
    """The files that an export writes."""

    state: ExportState
    files: list[ExportedFile]
    made_from: list[ExportSource]
    goes_to: list[ExportGoesTo]
    # The folder that keeps every version, from the project's own folder where it is inside it.
    kept_in: str | None


def _strings(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    return value


def _records(value: Any, label: str) -> list[Mapping[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    return value


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _sizes(manifest: Any) -> dict[str, int]:
    """How big each named file was the last time."""
    if manifest is None:
        return {}
    if not isinstance(manifest, dict):
        raise BadGatewayError(f"Asset has invalid {MANIFEST} metadata.")
    found = {}
    for entry in _records(manifest.get("artifacts"), MANIFEST):
        described, size = entry.get("metadata"), entry.get("size_bytes")
        if isinstance(described, dict) and type(size) is int and size >= 0:
            found[str(described.get("name"))] = size
    return found


def _kept_in(folder: str | None, root: Path) -> str | None:
    if folder is None:
        return None
    path = Path(folder)
    resolved = root.resolve()
    return path.relative_to(resolved).as_posix() if path.is_relative_to(resolved) else folder


def _made_from(
    reads: Mapping[str, Sequence[str]], dependencies: Sequence[str]
) -> list[ExportSource]:
    found = [
        ExportSource(relation=relation, asset_id=writer)
        for relation, writers in reads.items()
        for writer in (writers or [None])
    ]
    named = {source.asset_id for source in found}
    return found + [
        ExportSource(relation=None, asset_id=asset) for asset in dependencies if asset not in named
    ]


def _sent(names: Sequence[str], took: Mapping[str, Mapping[str, Any]]) -> ExportState:
    """What the records of the last delivery say about the places that it goes to now."""
    came_to = {took.get(name, {}).get("status") for name in names}
    if "failed" in came_to:
        return "failed"
    return "delivered" if came_to == {"delivered"} else "written"


def read_export(
    declared: Mapping[str, Any],
    wrote: Mapping[str, Any] | None,
    *,
    reads: Mapping[str, Sequence[str]],
    dependencies: Sequence[str],
    root: Path,
) -> Exported | None:
    """What an asset exports, from its own metadata and that of its latest run; else ``None``."""
    outputs = declared.get(OUTPUTS)
    if outputs is None:
        return None
    if not isinstance(outputs, dict) or any(not isinstance(path, str) for path in outputs.values()):
        raise BadGatewayError(f"Asset has invalid {OUTPUTS} metadata.")
    names = _strings(declared.get(DELIVER_TO), DELIVER_TO)
    state: ExportState | None = None
    deliveries: list[Mapping[str, Any]] = []
    if wrote is None:
        state = "never"
    elif held := _text(wrote.get(HELD)):
        # Its run was still being checked when it was written, so what happened since is on disk.
        record = held_export(held, root)
        if record is None:
            state = "unknown"
        else:
            # A delivery that failed is on record too, and leaves the set unreleased.
            deliveries = _records(record.get("deliveries"), DELIVERIES)
            if not record.get("released") and not deliveries:
                state = "waiting"
    else:
        deliveries = _records(wrote.get(DELIVERIES), DELIVERIES)
    sizes = _sizes(wrote.get(MANIFEST)) if wrote is not None else {}
    took = {str(item.get("destination")): item for item in deliveries}
    return Exported(
        state=state or _sent(names, took),
        files=[
            ExportedFile(name=name, path=path, size_bytes=sizes.get(name))
            for name, path in outputs.items()
        ],
        made_from=_made_from(reads, dependencies),
        goes_to=[
            ExportGoesTo(
                name=name,
                kind=_text(took.get(name, {}).get("kind")),
                location=_text(took.get(name, {}).get("location")),
                error=_text(took.get(name, {}).get("error")),
            )
            for name in names
        ],
        kept_in=_kept_in(_text(declared.get(KEPT_IN)), root),
    )
