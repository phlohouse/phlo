"""Alerts that wait in the project for Observatory to show them.

With ``observatory`` among ``alerts.to``, each alert is kept here as a file of its own, in
``.phlo/state/notices``. Whatever raises alerts can write there, inside a container or not,
and phlo-api reads them for the list behind the bell. After a week they go.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from phlo.alerts.core import project_root_or_default
from phlo.capabilities.alerts import AlertEvent
from phlo.logging_context import get_logger
from phlo.runs.journal import make_dir

logger = get_logger(__name__)

NOTICES = Path(".phlo") / "state" / "notices"
KEPT_FOR = timedelta(days=7)
# What repeats without end must not fill the folder before the week is over.
_MOST = 1000


def _stamp(moment: datetime) -> str:
    """A moment as the names begin with, so that names sort by when it happened."""
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%S%f")


def keep(event: AlertEvent, project_root: Path | None = None) -> None:
    """Keep one alert for Observatory. The same one kept twice is still one."""
    folder = project_root_or_default(project_root) / NOTICES
    make_dir(folder)
    name = hashlib.sha256(event.key.encode()).hexdigest()[:16]
    path = folder / f"{_stamp(event.occurred_at)}-{name}.json"
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(event.as_payload(), default=str) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
    _tidy(folder)


def _tidy(folder: Path) -> None:
    names = sorted((path.name for path in folder.glob("*.json")), reverse=True)
    oldest = _stamp(datetime.now(UTC) - KEPT_FOR)
    for at, name in enumerate(names):
        if at >= _MOST or name < oldest:
            with contextlib.suppress(OSError):
                (folder / name).unlink(missing_ok=True)


@lru_cache(maxsize=2 * _MOST)
def _read(path: Path) -> AlertEvent:
    # Nobody changes one after it is written, so each is read once.
    return AlertEvent.from_payload(json.loads(path.read_text(encoding="utf-8")))


def kept(project_root: Path | None = None) -> list[AlertEvent]:
    """The alerts of the last week, the oldest first."""
    folder = project_root_or_default(project_root) / NOTICES
    oldest = _stamp(datetime.now(UTC) - KEPT_FOR)
    found = []
    for path in sorted(folder.glob("*.json")):
        if path.name < oldest:
            continue
        try:
            found.append(_read(path))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("notice_unreadable", path=str(path), exc_info=True)
    return found
