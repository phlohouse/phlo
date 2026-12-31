"""Whether this lakehouse can go back in time: its sets, its schedule and where copies go."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from phlo.backup import schedule
from phlo.backup.checks import read_checks
from phlo.backup.engine import DEFAULT_DIR, list_backups
from phlo.config.project import (
    load_backup_config,
    load_project_model,
    project_timezone,
    runs_without_containers,
)
from phlo.config_schema import BackupConfig
from phlo.hosting.machine import on_host
from phlo.hostjobs.store import helper_state

_HELPER_OFF = "phlo.yaml says helper: false, so phlo does nothing by itself here"


def overview(project_dir: Path) -> dict[str, Any]:
    """Everything someone needs to know before they rely on, or go back to, a backup."""
    root = Path(project_dir).resolve()
    config = load_backup_config(root)
    checks = read_checks(root)
    remote = config.remote
    return {
        "backups": [
            {**row, "checked": checks.get(Path(row["path"]).name)} for row in list_backups(root)
        ],
        "schedule": schedule_report(root, config),
        "keep_days": config.retention.keep_days if config.retention else None,
        "keep_last": config.retention.keep_last if config.retention else None,
        "online": config.online,
        # Without containers a backup waits for the runs that are going on.
        "waits_for_runs": runs_without_containers(root),
        "remote": {
            "endpoint": remote.endpoint,
            "bucket": remote.bucket,
            "locked_days": remote.object_lock.days if remote.object_lock else None,
        }
        if remote
        else None,
        "free_bytes": shutil.disk_usage(_existing(root / DEFAULT_DIR)).free,
    }


def _existing(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def schedule_report(root: Path, config: BackupConfig) -> dict[str, Any]:
    """The schedule, its next run, how the last run went, and what is wrong with it."""
    project, zone = load_project_model(root), project_timezone(root)
    if project.host and not on_host(root):
        # Only the machine knows how the last one went.
        report = schedule.health(config.schedule, None, zone)
        if config.schedule:
            report["state"] = "ok"
        return {**report, "by": f"the machine {project.host.name}", "why_not": None}
    report = schedule.health(config.schedule, schedule.read_last_run(root), zone)
    if project.host:
        return {**report, "by": f"the machine {project.host.name}", "why_not": None}
    helper = helper_state(root)
    if config.schedule and not project.helper:
        report["problem"] = f"Nothing makes the backups: {_HELPER_OFF}"
    elif config.schedule and not (helper and helper.is_there):
        report["problem"] = (
            "phlo does not run on this computer, so no backup is made. "
            "To start it: phlo helper start"
        )
    return {**report, "by": "phlo", "why_not": None if project.helper else _HELPER_OFF}
