"""Scheduled backups: install the host's own scheduler entry and run the job.

Backups stop and start containers, so they run on the host, not in a
container: on Linux and macOS as a line in the user's crontab, on Windows as a
Task Scheduler task. ``backup.schedule`` in ``phlo.yaml`` records the cron
expression; ``phlo backup schedule enable`` installs it and ``disable``
removes it. Each run executes ``phlo backup run``: create a set (online when
``backup.online`` is on), upload it when ``backup.remote`` is set, prune by
``backup.retention``, and record the outcome in ``.phlo/backups/last-run.json``
so ``phlo backup schedule status`` and ``phlo doctor`` can show a missed or
failed run.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.backup import cron

Progress = Callable[[str], None]

LAST_RUN = Path(".phlo/backups/last-run.json")
LOG_FILE = Path(".phlo/logs/backup-schedule.log")
_MARKER = "# phlo-backup-schedule "
# Environment the job needs to find and reach the container engine.
_PASS_THROUGH = ("PATH", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "CONTAINER_HOST")
# A run that has not happened this long after its scheduled time is missed.
_GRACE = timedelta(hours=1)


class ScheduleError(RuntimeError):
    """The schedule could not be installed or read; the message says what to do."""


def _project_tag(project_dir: Path) -> str:
    return hashlib.sha256(str(project_dir.resolve()).encode()).hexdigest()[:12]


def job_argv() -> list[str]:
    """The command the scheduler runs: this interpreter's phlo, so the same install."""
    return [sys.executable, "-m", "phlo", "backup", "run"]


# -- cron (Linux, macOS) -------------------------------------------------------


def _read_crontab(run: Callable[..., subprocess.CompletedProcess[str]]) -> list[str]:
    try:
        completed = run(["crontab", "-l"], capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise ScheduleError(
            "crontab is not installed; install cron (e.g. `apt install cron`) or run "
            "`phlo backup run` from another scheduler"
        ) from exc
    if completed.returncode != 0:
        # "no crontab for <user>" is an empty table, anything else is a failure.
        if "no crontab" in (completed.stderr or "").lower():
            return []
        raise ScheduleError(f"crontab -l failed: {(completed.stderr or '').strip()}")
    return completed.stdout.splitlines()


def _write_crontab(lines: list[str], run: Callable[..., subprocess.CompletedProcess[str]]) -> None:
    text = "\n".join(lines).strip("\n")
    completed = run(
        ["crontab", "-"],
        input=(text + "\n") if text else "",
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise ScheduleError(f"crontab could not be written: {(completed.stderr or '').strip()}")


def cron_line(project_dir: Path, expression: str, env: dict[str, str] | None = None) -> str:
    """The crontab line for this project (tagged so it can be found and removed)."""
    project_dir = project_dir.resolve()
    env = dict(os.environ if env is None else env)
    exports = " ".join(
        f"{name}={shlex.quote(env[name])}" for name in _PASS_THROUGH if env.get(name)
    )
    log = shlex.quote(str(project_dir / LOG_FILE))
    command = " ".join(shlex.quote(part) for part in job_argv())
    body = (
        f"cd {shlex.quote(str(project_dir))} && mkdir -p {shlex.quote(str(project_dir / LOG_FILE.parent))}"
        f" && {exports + ' ' if exports else ''}{command} >> {log} 2>&1"
    )
    line = f"{body} {_MARKER}{_project_tag(project_dir)} {project_dir}"
    # cron turns an unescaped % anywhere in the command into a newline.
    return f"{expression} " + line.replace("%", "\\%")


def _is_ours(line: str, project_dir: Path) -> bool:
    return f"{_MARKER}{_project_tag(project_dir)} " in line


# -- Task Scheduler (Windows) ---------------------------------------------------


def _task_name(project_dir: Path) -> str:
    return f"phlo-backup-{_project_tag(project_dir)}"


def schtasks_args(project_dir: Path, expression: str) -> list[str]:
    """schtasks /Create arguments for the schedules Task Scheduler can express.

    Supported: every N minutes or hours, daily at a time, and weekly on given
    days at a time. Anything else is refused with the reason.
    """
    schedule = cron.parse(expression)
    fields = schedule.expression.split()
    minute, hour, dom, month, dow = fields
    run = " ".join(f'"{part}"' if " " in part else part for part in job_argv())
    command = f'cmd /c cd /d "{project_dir.resolve()}" && {run}'
    base = ["schtasks", "/Create", "/F", "/TN", _task_name(project_dir), "/TR", command]
    if dom != "*" or month != "*":
        raise ScheduleError(
            "Task Scheduler setup supports minute/hour steps, daily and weekly schedules; "
            f"{expression!r} restricts day of month or month"
        )
    if minute.startswith("*/") and hour == "*" and dow == "*":
        return [*base, "/SC", "MINUTE", "/MO", minute[2:]]
    if minute.isdigit() and hour.startswith("*/") and dow == "*":
        return [*base, "/SC", "HOURLY", "/MO", hour[2:], "/ST", f"00:{int(minute):02d}"]
    if minute.isdigit() and hour == "*" and dow == "*":
        return [*base, "/SC", "HOURLY", "/ST", f"00:{int(minute):02d}"]
    if minute.isdigit() and hour.isdigit():
        start = f"{int(hour):02d}:{int(minute):02d}"
        if dow == "*":
            return [*base, "/SC", "DAILY", "/ST", start]
        names = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
        days = ",".join(names[day] for day in sorted(schedule.weekdays))
        return [*base, "/SC", "WEEKLY", "/D", days, "/ST", start]
    raise ScheduleError(
        f"Task Scheduler cannot express {expression!r}; use a daily, weekly or "
        "every-N-minutes/hours schedule"
    )


# -- public API -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Installed:
    """What the host scheduler holds for this project."""

    scheduler: str
    entry: str | None


def install(
    project_dir: Path,
    expression: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    windows: bool | None = None,
) -> Installed:
    """Install (or replace) this project's scheduler entry; return it."""
    expression = cron.parse(expression).expression
    windows = os.name == "nt" if windows is None else windows
    if windows:
        args = schtasks_args(project_dir, expression)
        completed = run(args, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            raise ScheduleError(f"schtasks failed: {(completed.stderr or '').strip()}")
        return Installed("task-scheduler", _task_name(project_dir))
    lines = [line for line in _read_crontab(run) if not _is_ours(line, project_dir)]
    line = cron_line(project_dir, expression)
    _write_crontab([*lines, line], run)
    return Installed("cron", line)


def remove(
    project_dir: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    windows: bool | None = None,
) -> bool:
    """Remove this project's scheduler entry; return whether there was one."""
    windows = os.name == "nt" if windows is None else windows
    if windows:
        completed = run(
            ["schtasks", "/Delete", "/F", "/TN", _task_name(project_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.returncode == 0
    lines = _read_crontab(run)
    kept = [line for line in lines if not _is_ours(line, project_dir)]
    if len(kept) == len(lines):
        return False
    _write_crontab(kept, run)
    return True


def installed(
    project_dir: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    windows: bool | None = None,
) -> Installed:
    """Return this project's scheduler entry, if any."""
    windows = os.name == "nt" if windows is None else windows
    if windows:
        completed = run(
            ["schtasks", "/Query", "/TN", _task_name(project_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        return Installed(
            "task-scheduler", _task_name(project_dir) if completed.returncode == 0 else None
        )
    try:
        lines = _read_crontab(run)
    except ScheduleError:
        return Installed("cron", None)
    return Installed("cron", next((line for line in lines if _is_ours(line, project_dir)), None))


def installed_expression(entry: str | None) -> str | None:
    """The cron expression at the start of an installed crontab line."""
    if not entry:
        return None
    fields = entry.split()
    return " ".join(fields[:5]) if len(fields) >= 5 else None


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
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Whether the schedule is keeping up: next run, last run, and any problem."""
    if not expression:
        return {"state": "off"}
    schedule = cron.parse(expression)
    local_now = (now or datetime.now(UTC)).astimezone().replace(tzinfo=None)
    report: dict[str, Any] = {
        "state": "ok",
        "schedule": schedule.expression,
        "next_run": schedule.next_after(local_now).isoformat(),
    }
    due = schedule.previous_at_or_before(local_now - _GRACE)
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
    success_local = (
        datetime.fromisoformat(str(success)).astimezone().replace(tzinfo=None) if success else None
    )
    if success_local is not None and success_local < due:
        report["state"] = "missed"
        report["missed_since"] = due.isoformat()
    return report


def run_job(project_dir: Path, *, progress: Progress = lambda _message: None) -> dict[str, Any]:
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
            project_dir, reason="scheduled", progress=progress, online=config.online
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
