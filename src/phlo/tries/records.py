"""What each try did, kept as one JSON file per try in ``.phlo/tries``.

A record names the try's copies and holds its counts. It never holds values
from the tables: samples are read from the copies when someone asks.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.capabilities.lake_copies import LAKE_COPY_DAYS
from phlo.exceptions import PhloConfigError
from phlo.tries.compare import TableComparison

_NAME = re.compile(r"^[a-z0-9_-]+-\d+$")


@dataclass(slots=True)
class TryRecord:
    """One try. ``status`` is running, success, failed or interrupted."""

    name: str
    model: str
    ref: str
    base_ref: str
    created_at: datetime
    status: str = "running"
    partition: str | None = None
    run_id: str | None = None
    error: str | None = None
    assets: list[dict[str, Any]] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)
    comparisons: list[TableComparison] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # The change it tried (phlo.changes) and exactly which text of it.
    change: str | None = None
    digest: str | None = None

    @property
    def expires_at(self) -> datetime:
        return self.created_at + timedelta(days=LAKE_COPY_DAYS)

    def to_dict(self) -> dict[str, Any]:
        """The record as JSON-ready data."""
        return {
            **asdict(self),
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


def records_dir() -> Path:
    """Return the project's folder of try records."""
    from phlo.config.env import resolve_project_root

    return Path(resolve_project_root(None)) / ".phlo" / "tries"


def reserve_name(model: str) -> str:
    """Claim the next free ``<model>-<number>`` by creating its record file."""
    slug = re.sub(r"[^a-z0-9_-]+", "_", model.lower()).strip("-_") or "model"
    directory = records_dir()
    directory.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        try:
            os.close(os.open(directory / f"{slug}-{number}.json", os.O_CREAT | os.O_EXCL, 0o644))
        except FileExistsError:
            number += 1
            continue
        return f"{slug}-{number}"


def write_record(record: TryRecord) -> None:
    """Replace the record's file in one step."""
    path = _path(record.name)
    handle, scratch = tempfile.mkstemp(dir=path.parent, prefix=".try-", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(record.to_dict(), stream, indent=2)
    Path(scratch).chmod(0o644)
    Path(scratch).replace(path)


def _path(name: str) -> Path:
    if not _NAME.fullmatch(name):
        raise _unknown(name)
    return records_dir() / f"{name}.json"


def _unknown(name: str) -> PhloConfigError:
    known = [record.name for record in list_records()]
    return PhloConfigError(
        message=f"There is no try called {name!r}",
        suggestions=["Existing tries: " + ", ".join(known) if known else "No tries exist"],
    )


def _load(path: Path) -> TryRecord | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Reserved but not written yet, or being removed.
        return None
    data.pop("expires_at", None)
    data["created_at"] = datetime.fromisoformat(data["created_at"])
    data["comparisons"] = [TableComparison(**item) for item in data["comparisons"]]
    return TryRecord(**data)


def read_record(name: str) -> TryRecord:
    """Return the try called ``name``, or refuse naming the ones that exist."""
    record = _load(_path(name))
    if record is None:
        raise _unknown(name)
    return record


def list_records() -> list[TryRecord]:
    """Return every try, newest first."""
    records = [record for path in records_dir().glob("*.json") if (record := _load(path))]
    return sorted(records, key=lambda record: record.created_at, reverse=True)


def delete_record(name: str) -> None:
    """Forget the try; one that is already gone is fine."""
    _path(name).unlink(missing_ok=True)
