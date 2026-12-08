"""The ``retention`` policy argument: validation and normalisation.

Shared by every ingestion decorator, the dbt model ``meta`` and the project's
``phlo.yaml``, so a policy means the same thing wherever it is written. This
module only validates and describes a policy; it never touches a table and
imports no engine.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger

logger = get_logger(__name__)

RETENTION_METADATA_KEY = "phlo/retention"
POLICY_KEYS = frozenset({"column", "keep", "snapshots", "store"})
# The recommended floor for destructive history expiry (see
# phlo.capabilities.maintenance). A shorter window the user asks for explicitly
# is honoured with a warning, not refused.
MIN_SNAPSHOT_WINDOW = timedelta(hours=168)

_DURATION = re.compile(r"^(\d+)\s*([smhdw])$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_STORE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def parse_duration(value: Any, *, field: str = "duration") -> timedelta:
    """Return the ``timedelta`` for ``"400d"``-style text (units s, m, h, d, w).

    Raises: PhloConfigError when the value is not a positive duration.
    """
    if isinstance(value, timedelta):
        parsed = value
    else:
        match = _DURATION.match(value.strip()) if isinstance(value, str) else None
        if match is None:
            raise PhloConfigError(
                message=f"retention {field} must be a duration such as '400d' or '36h', got {value!r}",
                suggestions=["Use an integer followed by s, m, h, d or w"],
            )
        parsed = timedelta(seconds=int(match.group(1)) * _UNIT_SECONDS[match.group(2)])
    if parsed <= timedelta(0):
        raise PhloConfigError(message=f"retention {field} must be greater than zero")
    return parsed


def format_duration(value: timedelta) -> str:
    """Return the shortest exact ``"400d"``-style text for a duration."""
    seconds = int(value.total_seconds())
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds % size == 0:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """Delete rows whose ``column`` is older than ``keep``; optionally expire history.

    ``snapshots`` is the age past which table history (snapshots and the data
    files only they reference) is expired, so deleted rows are really gone
    rather than still readable by time travel. ``store`` names the table store
    that holds the table; unset, it is the project's configured table store.
    """

    column: str
    keep: timedelta
    snapshots: timedelta | None = None
    store: str | None = None

    def to_metadata(self) -> dict[str, str]:
        """Return the serialisable form recorded in asset metadata."""
        out = {"column": self.column, "keep": format_duration(self.keep)}
        if self.snapshots is not None:
            out["snapshots"] = format_duration(self.snapshots)
        if self.store is not None:
            out["store"] = self.store
        return out


def snapshot_floor_warning(snapshots: timedelta | None) -> str | None:
    """Return the warning for a ``snapshots`` window under the recommended floor, else None."""
    if snapshots is None or snapshots >= MIN_SNAPSHOT_WINDOW:
        return None
    return (
        f"retention snapshots {format_duration(snapshots)} is shorter than the recommended "
        f"{format_duration(MIN_SNAPSHOT_WINDOW)}: table history, and with it time travel and "
        "recovery of deleted rows, is expired sooner"
    )


def normalize_retention(
    value: Mapping[str, Any] | RetentionPolicy | None,
) -> RetentionPolicy | None:
    """Validate a ``retention`` argument; ``None`` (the default) means no retention.

    Raises: PhloConfigError for an unknown key, a missing ``column`` or ``keep``,
    or a malformed duration. A ``snapshots`` window under the recommended floor
    is the user's choice: it is kept and logged as a warning.
    """
    if value is None:
        return None
    if isinstance(value, RetentionPolicy):
        return value
    if not isinstance(value, Mapping):
        raise PhloConfigError(
            message="retention must be a mapping such as {'column': 'event_ts', 'keep': '400d'}"
        )
    unknown = sorted(set(value) - POLICY_KEYS)
    if unknown:
        raise PhloConfigError(
            message=f"unknown retention key(s): {', '.join(unknown)}",
            suggestions=[f"Valid keys: {', '.join(sorted(POLICY_KEYS))}"],
        )
    column = value.get("column")
    if not isinstance(column, str) or not _IDENTIFIER.match(column):
        raise PhloConfigError(
            message=f"retention column must be a plain column name, got {column!r}",
            suggestions=["Name the timestamp or date column that rows are aged by"],
        )
    if "keep" not in value:
        raise PhloConfigError(message="retention needs 'keep', the age past which rows are deleted")
    keep = parse_duration(value["keep"], field="keep")
    snapshots = None
    if value.get("snapshots") is not None:
        snapshots = parse_duration(value["snapshots"], field="snapshots")
        warning = snapshot_floor_warning(snapshots)
        if warning:
            logger.warning(
                "retention_snapshots_below_recommended_floor",
                snapshots=format_duration(snapshots),
                recommended=format_duration(MIN_SNAPSHOT_WINDOW),
                message=warning,
            )
    store = value.get("store")
    if store is not None and (not isinstance(store, str) or not _STORE_NAME.match(store)):
        raise PhloConfigError(
            message=f"retention store must be a table store name such as 'iceberg', got {store!r}",
            suggestions=["Leave store out to use the project's configured table store"],
        )
    return RetentionPolicy(column=column, keep=keep, snapshots=snapshots, store=store)


def retention_metadata(policy: RetentionPolicy | None, tables: list[str]) -> dict[str, Any]:
    """Return the asset-metadata entry for a policy, or ``{}`` when none is set.

    ``tables`` are the fully qualified tables the policy applies to.
    """
    if policy is None:
        return {}
    return {RETENTION_METADATA_KEY: {**policy.to_metadata(), "tables": list(tables)}}
