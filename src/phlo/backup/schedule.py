"""Scheduled backups: turning them on and off, and one run of them.

``backup.schedule`` in ``phlo.yaml`` holds the time, and the helper on the host starts
``phlo backup run`` then (see :mod:`phlo.hostjobs.upkeep`). Each run creates a set (online
when ``backup.online`` is on), uploads it when ``backup.remote`` is set, prunes by
``backup.retention``, and records the outcome in ``.phlo/backups/last-run.json`` so
``phlo backup schedule status`` and ``phlo doctor`` can show a missed or failed run.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

from phlo import cron
from phlo.backup.folder import ProjectServices
from phlo.hostjobs import boot
from phlo.hostjobs.helper import ensure_running

Progress = Callable[[str], None]

LAST_RUN = Path(".phlo/backups/last-run.json")
# A run that has not happened this long after its scheduled time is missed.
_GRACE = timedelta(hours=1)
# The crontab made the backups before the helper did. Left there, it would make them too.
_FORMER = boot.BootCommand("backup-schedule", ("backup", "run"), Path())


class ScheduleError(RuntimeError):
    """A scheduled backup did not work; the message says why."""


def begin(root: Path) -> str | None:
    """Have the helper make the backups. Returns what keeps it from that after a restart."""
    ensure_running(root)
    try:
        boot.remove(root, _FORMER)
        boot.install(root, boot.HELPER)
    except (boot.BootError, OSError) as exc:
        return f"After a restart of this computer, start phlo by hand: {exc}"
    if os.name != "nt" and (missing := lacks_after_restart(root)):
        # Task Scheduler gives a task its user's own variables.
        return (
            "After a restart of this computer, phlo does not have the variables of this shell, and "
            f"without them a backup fails: {missing}\nKeep keys and tokens in the files phlo reads."
        )
    return None


def end(root: Path) -> None:
    """Leave nothing of the backups with the computer's scheduler, where it has one."""
    with contextlib.suppress(boot.BootError, OSError):
        boot.remove(root, _FORMER)
        boot.remove(root, boot.HELPER)


# Opens what a backup needs: the project's secrets, and the keys of the bucket.
_OPENS_ALL = """
from pathlib import Path
import sys
from phlo.backup.remote import load_backup_environment, resolve_credentials
from phlo.config.project import load_backup_config
from phlo.config.project_secrets import read_project_secrets
root = Path.cwd()
try:
    read_project_secrets(root / ".phlo")
    if load_backup_config(root).remote:
        resolve_credentials(load_backup_environment(root))
except Exception as exc:
    sys.exit(str(exc))
"""


def lacks_after_restart(root: Path, env: Mapping[str, str] | None = None) -> str | None:
    """What a backup could not open when phlo starts with the computer, and not from this shell.

    Keys and tokens are not copied into the crontab, where they would be readable, so a run
    needs them in a file or in ``.phlo/secrets``.
    """
    completed = subprocess.run(
        [sys.executable, "-c", _OPENS_ALL],
        cwd=root,
        env=boot.given_after_boot(os.environ if env is None else env),
        capture_output=True,
        text=True,
        check=False,
    )
    return (
        (completed.stderr.strip()[-1000:] or "phlo did not start") if completed.returncode else None
    )


def read_last_run(project_dir: Path) -> dict[str, Any] | None:
    """The recorded outcome of the latest scheduled run, if any."""
    path = Path(project_dir) / LAST_RUN
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_last_run(project_dir: Path, record: dict[str, Any]) -> None:
    """Record a run's outcome; on success also remember it as the last success."""
    path = Path(project_dir) / LAST_RUN
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = read_last_run(project_dir) or {}
    if record.get("status") == "success":
        record["last_success_at"] = record.get("finished_at")
    else:
        record["last_success_at"] = previous.get("last_success_at")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def health(
    expression: str | None,
    last_run: dict[str, Any] | None,
    zone: tzinfo,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Whether the schedule is keeping up: next run, last run, and any problem."""
    if not expression:
        return {"state": "off"}
    schedule = cron.parse(expression)
    now = now or datetime.now(UTC)
    report: dict[str, Any] = {
        "state": "ok",
        "schedule": schedule.expression,
        "next_run": schedule.next_instant(now, zone).isoformat(),
    }
    if last_run:
        report["last_run"] = {
            key: last_run.get(key)
            for key in ("status", "finished_at", "backup_id", "error", "last_success_at")
        }
        if last_run.get("status") == "failed":
            report["state"] = "failed"
            return report
    success = (last_run or {}).get("last_success_at")
    if success is None:
        report["state"] = "never_run"
        return report
    due = schedule.latest_instant(now - _GRACE, zone)
    if datetime.fromisoformat(str(success)) < due:
        report["state"] = "missed"
        report["missed_since"] = due.isoformat()
    return report


def run_job(
    project_dir: Path,
    *,
    progress: Progress = lambda _message: None,
    services: ProjectServices | None = None,
    tables: Callable[[], list[str] | None] = lambda: None,
) -> dict[str, Any]:
    """One scheduled run: create, upload, prune; always records the outcome.

    Raises the underlying error after recording it, so the scheduler sees a
    non-zero exit and the log holds the message.
    """
    from phlo.backup import prune as pruning
    from phlo.backup.checks import check_backup
    from phlo.backup.engine import BackupBusy, create_backup
    from phlo.backup.remote import configured_store
    from phlo.config.project import load_backup_config

    project_dir = Path(project_dir).resolve()
    started = datetime.now(UTC).isoformat()
    record: dict[str, Any] = {"started_at": started, "status": "failed"}
    try:
        config = load_backup_config(project_dir)
        result = create_backup(
            project_dir,
            reason="scheduled",
            progress=progress,
            online=config.online,
            services=services,
            tables=tables,
        )
        record["backup_id"] = result.backup_id
        record["mode"] = result.manifest.get("mode")
        record["paused_services"] = result.manifest.get("paused_services")
        record["warnings"] = list(result.warnings)
        progress("Checking the backup")
        checked = check_backup(project_dir, result.path)
        if not checked.ok:
            raise ScheduleError(
                "the backup was written but is damaged: " + "; ".join(checked.problems)
            )
        store = configured_store(project_dir, progress=progress)
        if store is not None:
            record["remote_warnings"] = store.upload(result.path)
        if config.retention is not None:
            record["prune"] = pruning.prune(
                project_dir,
                config.retention,
                apply=True,
                store=store if config.retention.remote else None,
                progress=progress,
            )
        record["status"] = "success"
    except BackupBusy as exc:
        # A manual backup or restore is running: this slot is skipped, not failed.
        record["status"] = "skipped"
        record["error"] = str(exc)
        return record
    except Exception as exc:
        record["error"] = str(exc)
        raise
    finally:
        record["finished_at"] = datetime.now(UTC).isoformat()
        write_last_run(project_dir, record)
    return record
