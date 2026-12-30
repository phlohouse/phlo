"""Whether this lakehouse can go back in time: its sets, its schedule and where copies go."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.backup import cron, schedule
from phlo.backup.checks import read_checks
from phlo.backup.engine import DEFAULT_DIR, list_backups
from phlo.config.project import (
    load_backup_config,
    load_project_model,
    project_timezone,
    runs_without_containers,
)
from phlo.hosting.machine import on_host

if TYPE_CHECKING:
    from phlo.config_schema import BackupConfig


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
    if host := load_project_model(root).host:
        return _on_machine(root, config, host.name)
    entry = schedule.installed(root)
    report = schedule.health(config.schedule, schedule.read_last_run(root))
    report["installed"] = entry.entry is not None
    report["scheduler"] = entry.scheduler
    report["why_not"] = entry.why_not
    installed = schedule.installed_expression(entry.entry) if entry.scheduler == "cron" else None
    if config.schedule and not entry.entry:
        report["problem"] = (
            "phlo.yaml has a backup schedule, but this computer does not run it. "
            "To run it here: phlo backup schedule enable"
        )
    elif installed and config.schedule and installed != config.schedule:
        report["problem"] = (
            f"the installed schedule ({installed}) differs from backup.schedule; "
            "run phlo backup schedule enable"
        )
    return report


def _on_machine(root: Path, config: BackupConfig, name: str) -> dict[str, Any]:
    """The same for a project of ``phlo host add``, whose machine does the backups."""
    here = on_host(root)
    report = schedule.health(config.schedule, schedule.read_last_run(root) if here else None)
    if config.schedule and not here:
        # Only the machine knows how the last one went.
        soon = cron.parse(config.schedule).next_instant(datetime.now(UTC), project_timezone(root))
        report.update(state="ok", next_run=soon.isoformat())
    return {
        **report,
        "installed": bool(config.schedule),
        "scheduler": f"the machine {name}",
        "why_not": None,
    }
