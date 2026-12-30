"""Alerts that a destination could not take yet, kept until it can.

:func:`deliver` sends each event to each destination of ``alerts.to`` once. What
one of them does not take waits in ``.phlo/state/alerts``, for that destination
alone, and :func:`deliver_waiting`, which the orchestrators call every minute,
tries it again: after a minute, then after longer and longer, for three days.

An alert waits for an entry of ``alerts.to`` as phlo.yaml has it, so one that
waits for ``${ALERTS_URL}`` goes to the new address once the secret is put right.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.alerts.core import (
    AlertsConfigError,
    ResolvedDestination,
    prepared,
    project_root_or_default,
    resolve_each,
    send_to,
)
from phlo.capabilities.alerts import AlertDeliveryError, AlertEvent
from phlo.logging_context import get_logger
from phlo.process_lock import hold_lock

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

logger = get_logger(__name__)

WAITING = Path(".phlo") / "state" / "alerts"
_GIVE_UP_AFTER = timedelta(days=3)
_LONGEST_WAIT = timedelta(hours=1)
# Sent each minute, so a retry due just after this look is not a minute late.
_FIRST_WAIT = timedelta(seconds=30)


def deliver(events: Iterable[AlertEvent], project_root: Path | None = None) -> list[str]:
    """Send each event the ``alerts:`` setting asks for; keep what does not arrive.

    Returns why some did not arrive yet. The caller is done with them all: they
    wait here. Raises AlertDeliveryError when one could neither be sent nor kept.
    """
    root = project_root_or_default(project_root)
    wanted = prepared(events, root)
    if not wanted:
        return []
    problems: list[str] = []
    lost: list[str] = []
    for reference, target in resolve_each(root):
        for event in wanted:
            error = _attempt(target, event)
            if error is None:
                continue
            problems.append(error)
            try:
                _keep(root, reference, event)
            except OSError as exc:
                lost.append(f"{error} (and it could not be kept: {exc})")
    if lost:
        raise AlertDeliveryError("Alert delivery failed: " + "; ".join(lost))
    return problems


def deliver_waiting(project_root: Path | None = None) -> int:
    """Try the alerts that wait and are due again. Returns how many arrived."""
    root = project_root_or_default(project_root)
    folder = root / WAITING
    if not any(folder.glob("*.json")):
        return 0
    targets = dict(resolve_each(root))
    arrived = 0
    with hold_lock(folder / ".lock") as held:
        if held:
            for path in sorted(folder.glob("*.json")):
                arrived += _again(path, targets)
    return arrived


def _again(path: Path, targets: Mapping[str, ResolvedDestination | AlertsConfigError]) -> bool:
    now = datetime.now(UTC)
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        event = AlertEvent.from_payload(kept["event"])
        since, due = (datetime.fromisoformat(kept[name]) for name in ("since", "due"))
        target = targets.get(kept["destination"])
        tries = int(kept["tries"])
    except FileNotFoundError:
        return False
    except (ValueError, KeyError, TypeError):
        logger.warning("waiting_alert_unreadable", path=str(path), exc_info=True)
        path.unlink(missing_ok=True)
        return False
    if target is None:
        # Alerts no longer go there.
        path.unlink(missing_ok=True)
        return False
    if due > now:
        return False
    if _attempt(target, event) is None:
        path.unlink(missing_ok=True)
        return True
    if now - since > _GIVE_UP_AFTER:
        logger.error("alert_given_up", kind=event.kind, key=event.key, tries=tries + 1)
        path.unlink(missing_ok=True)
        return False
    wait = min(timedelta(minutes=2**tries), _LONGEST_WAIT) if tries < 10 else _LONGEST_WAIT
    _write(path, {**kept, "tries": tries + 1, "due": (now + wait - _FIRST_WAIT).isoformat()})
    return False


def _attempt(target: ResolvedDestination | AlertsConfigError, event: AlertEvent) -> str | None:
    """Send one event; the reason when it did not arrive."""
    if isinstance(target, AlertsConfigError):
        logger.error("alert_delivery_failed", kind=event.kind, key=event.key, error=str(target))
        return str(target)
    return send_to(target, event)


def _keep(root: Path, reference: str, event: AlertEvent) -> None:
    folder = root / WAITING
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(f"{reference}\n{event.key}".encode()).hexdigest()[:32]
    now = datetime.now(UTC)
    _write(
        folder / f"{name}.json",
        {
            "destination": reference,
            "event": event.as_payload(),
            "tries": 1,
            "since": now.isoformat(),
            "due": (now + _FIRST_WAIT).isoformat(),
        },
    )


def _write(path: Path, value: Mapping[str, Any]) -> None:
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(value, default=str) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
