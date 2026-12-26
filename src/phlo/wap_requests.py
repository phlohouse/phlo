"""What a person asked to happen to a WAP run, kept until the next promotion check does it."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_LIMIT = 16 * 1024
_REASON_LIMIT = 2000


class WapRequestError(ValueError):
    """A request that cannot be made, with a reason fit to show a person."""


class WapRequests:
    """Write-once request files, one for each run, in a folder of ``.phlo/state``."""

    folder: str
    schema: str
    error: type[WapRequestError] = WapRequestError

    def __init__(self, project_root: Path):
        self.directory = project_root / ".phlo" / "state" / self.folder

    def path(self, logical_run_id: str) -> Path:
        """Locate the request file for one run."""
        if not _ID.fullmatch(logical_run_id):
            raise self.error("Invalid WAP run ID.")
        return self.directory / f"{logical_run_id}.json"

    def read(self, logical_run_id: str) -> dict[str, Any] | None:
        """Return the request for this run, or None when there is none or it is damaged."""
        try:
            with self.path(logical_run_id).open("rb") as handle:
                raw = handle.read(_LIMIT + 1)
            payload = json.loads(raw)
        except (OSError, ValueError):
            return None
        if (
            len(raw) > _LIMIT
            or not isinstance(payload, dict)
            or payload.get("schema_version") != self.schema
            or payload.get("logical_run_id") != logical_run_id
            or not isinstance(payload.get("actor"), str)
        ):
            return None
        return payload

    def requested(self) -> list[str]:
        """Runs with a request, oldest name first."""
        try:
            names = sorted(path.stem for path in self.directory.glob("*.json"))
        except OSError:
            return []
        return [name for name in names if _ID.fullmatch(name)]

    def record(
        self, logical_run_id: str, *, actor: str, reason: str | None, **details: Any
    ) -> dict[str, Any]:
        """Write a request once; asking again keeps the first request."""
        if not actor or not actor.strip():
            raise self.error("Who is asking is unknown.")
        reason = (reason or "").strip() or None
        if reason is not None and len(reason) > _REASON_LIMIT:
            raise self.error(f"The reason is longer than {_REASON_LIMIT} characters.")
        existing = self.read(logical_run_id)
        if existing is not None:
            return existing
        payload = {
            "schema_version": self.schema,
            "logical_run_id": logical_run_id,
            "actor": actor.strip(),
            "requested_at": datetime.now(UTC).isoformat(),
            "reason": reason,
            **details,
        }
        path = self.path(logical_run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(json.dumps(payload, indent=2).encode())
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            return self.read(logical_run_id) or payload
        finally:
            temporary.unlink(missing_ok=True)
        return payload

    def finish(self, logical_run_id: str) -> None:
        """Remove a request once it has been carried out or can never be."""
        try:
            self.path(logical_run_id).unlink(missing_ok=True)
        except (OSError, WapRequestError):
            return
