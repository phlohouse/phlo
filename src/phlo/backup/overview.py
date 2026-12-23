"""Whether this lakehouse can go back in time: its sets, its schedule and where copies go."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from phlo.backup import schedule
from phlo.backup.checks import read_checks
from phlo.backup.engine import DEFAULT_DIR, list_backups
from phlo.backup.stack import StackError, require_containers
from phlo.config.project import load_backup_config
from phlo.config_schema import BackupConfig


def overview(project_dir: Path) -> dict[str, Any]:
    """Everything someone needs to know before they rely on, or go back to, a backup."""
    root = Path(project_dir).resolve()
    config = load_backup_config(root)
    try:
        require_containers(root)
        not_possible = None
    except StackError as exc:
        not_possible = str(exc)
    checks = read_checks(root)
    remote = config.remote
    return {
        "not_possible": not_possible,
        "backups": [
            {**row, "checked": checks.get(str(row["backup_id"]))} for row in list_backups(root)
        ],
        "schedule": schedule_report(root, config),
        "keep_days": config.retention.keep_days if config.retention else None,
        "keep_last": config.retention.keep_last if config.retention else None,
        "online": config.online,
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
    entry = schedule.installed(root)
    report = schedule.health(config.schedule, schedule.read_last_run(root))
    report["installed"] = entry.entry is not None
    report["scheduler"] = entry.scheduler
    installed = schedule.installed_expression(entry.entry) if entry.scheduler == "cron" else None
    if config.schedule and not entry.entry:
        report["problem"] = "backup.schedule is set but nothing is installed on this host"
    elif installed and config.schedule and installed != config.schedule:
        report["problem"] = (
            f"the installed schedule ({installed}) differs from backup.schedule; "
            "run phlo backup schedule enable"
        )
    return report
