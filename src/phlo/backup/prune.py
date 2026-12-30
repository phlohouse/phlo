"""Prune old backup sets by the project's ``backup.retention`` policy.

A set is kept when any rule keeps it: one of the newest ``keep_last`` sets, or
younger than ``keep_days``. Whatever the rules say, pruning never deletes the
newest whole set, a set whose manifest cannot be read, or a set an upgrade
journal names (``phlo upgrade rollback`` restores it). A set found damaged
counts for no rule but its age, and the newest one kept is read back before
anything is deleted. In a bucket, only this project's own sets are looked at, and
the newest one kept must have all its files, in full size. After local sets go,
archived WAL older than the oldest kept base backup is removed, since nothing
can replay it any more.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo.config_schema import BackupRetentionConfig

Progress = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class PrunePlan:
    """Which sets a policy keeps (with why) and which it deletes."""

    keep: dict[str, list[str]] = field(default_factory=dict)
    delete: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """The plan as JSON-friendly data."""
        return {"keep": self.keep, "delete": self.delete}


def _created(row: dict[str, Any]) -> datetime | None:
    raw = row.get("created_at")
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def plan(
    rows: Iterable[dict[str, Any]],
    policy: BackupRetentionConfig,
    *,
    now: datetime | None = None,
    protected: dict[str, str] | None = None,
) -> PrunePlan:
    """Decide what ``policy`` keeps among ``rows`` (as ``list_backups`` returns them)."""
    now = now or datetime.now(UTC)
    protected = protected or {}
    ordered = sorted(rows, key=lambda row: str(row["backup_id"]), reverse=True)
    keep: dict[str, list[str]] = {}
    delete: list[str] = []
    newest_whole = next(
        (
            str(row["backup_id"])
            for row in ordered
            if row.get("readable") and _created(row) and not row.get("damaged")
        ),
        None,
    )
    readable_index = 0
    for row in ordered:
        backup_id = str(row["backup_id"])
        reasons: list[str] = []
        created = _created(row)
        if not row.get("readable") or created is None:
            reasons.append("manifest unreadable")
        else:
            if not row.get("damaged"):
                readable_index += 1
                if policy.keep_last is not None and readable_index <= policy.keep_last:
                    reasons.append(f"newest {policy.keep_last}")
            elif newest_whole is None:
                reasons.append("damaged, but no set is whole")
            if policy.keep_days is not None and now - created < timedelta(days=policy.keep_days):
                reasons.append(f"younger than {policy.keep_days} days")
            if backup_id == newest_whole and not reasons:
                reasons.append("newest set")
        if backup_id in protected:
            reasons.append(protected[backup_id])
        if reasons:
            keep[backup_id] = reasons
        else:
            delete.append(backup_id)
    return PrunePlan(keep=keep, delete=delete)


def protected_by_upgrades(project_dir: Path) -> dict[str, str]:
    """Backups that an upgrade could still roll back to (``phlo upgrade rollback``)."""
    from phlo.upgrade.engine import upgrade_history

    try:
        history = upgrade_history(Path(project_dir))
    except (OSError, ValueError, KeyError):
        return {}
    return {
        str(item["backup_id"]): f"upgrade {item['token']} can roll back to it"
        for item in history
        if item.get("backup_id") and item.get("state") not in {"aborted", "rolled_back"}
    }


def apply_local(project_dir: Path, pruned: PrunePlan, progress: Progress) -> list[str]:
    """Delete the plan's local sets; return the ids deleted."""
    from phlo.backup.engine import _ID_PATTERN, DEFAULT_DIR

    root = Path(project_dir).resolve() / DEFAULT_DIR
    deleted = []
    for backup_id in pruned.delete:
        if not _ID_PATTERN.match(backup_id):
            continue
        path = root / backup_id
        if path.is_dir() and not path.is_symlink():
            progress(f"Deleting backup {backup_id}")
            shutil.rmtree(path)
            deleted.append(backup_id)
    return deleted


def oldest_needed_wal(project_dir: Path, kept: Iterable[str]) -> dict[str, str]:
    """Per WAL-archiving service, the first archived segment a kept base backup needs."""
    import json

    from phlo.backup.engine import DEFAULT_DIR, MANIFEST_NAME

    root = Path(project_dir).resolve() / DEFAULT_DIR
    oldest: dict[str, str] = {}
    for backup_id in kept:
        try:
            manifest = json.loads((root / backup_id / MANIFEST_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        services = ((manifest.get("parts") or {}).get("pitr") or {}).get("services") or {}
        for service, record in services.items():
            start = record.get("start_wal")
            # Compare positions without the timeline prefix: a later timeline's
            # segment name sorts after an earlier one's at the same position.
            if start and (service not in oldest or start[8:] < oldest[service][8:]):
                oldest[service] = start
    return oldest


def _plan_checked(
    rows: list[dict[str, Any]],
    policy: BackupRetentionConfig,
    protected: dict[str, str],
    is_whole: Callable[[dict[str, Any]], bool] | None,
    progress: Progress,
) -> PrunePlan:
    """Plan ``rows``, checking the newest set that stays with ``is_whole``.

    A set can go bad after its last check, and the ones before it are then all
    there is. So before anything goes, the newest set that stays is read once
    more, and when it is damaged the plan is made again without it.
    """
    while True:
        planned = plan(rows, policy, protected=protected)
        newest = next(
            (
                row
                for row in rows
                if row.get("readable")
                and not row.get("damaged")
                and str(row["backup_id"]) in planned.keep
            ),
            None,
        )
        if is_whole is None or not planned.delete or newest is None:
            return planned
        progress(f"Checking backup {newest['backup_id']} before older ones go")
        if is_whole(newest):
            return planned
        newest["damaged"] = True
        progress(f"Backup {newest['backup_id']} is damaged and does not count as one to keep")


def _plan_local(
    project_dir: Path,
    policy: BackupRetentionConfig,
    protected: dict[str, str],
    *,
    read_back: bool,
    progress: Progress,
) -> PrunePlan:
    """Plan the local sets by what is known of each; ``read_back`` checks the newest kept."""
    from phlo.backup.checks import check_backup, read_checks
    from phlo.backup.engine import list_backups

    checks = read_checks(project_dir)
    rows = []
    for row in list_backups(project_dir):
        # Checks and deletions go by folder. A copied or renamed one still holds the old id.
        name = Path(row["path"]).name
        damaged = name != row["backup_id"] or checks.get(name, {}).get("ok") is False
        rows.append({**row, "backup_id": name, "damaged": damaged})

    def is_whole(row: dict[str, Any]) -> bool:
        return check_backup(project_dir, Path(row["path"])).ok

    return _plan_checked(rows, policy, protected, is_whole if read_back else None, progress)


def prune(
    project_dir: Path,
    policy: BackupRetentionConfig,
    *,
    apply: bool,
    store: Any | None = None,
    progress: Progress = lambda _message: None,
    stack: Any | None = None,
) -> dict[str, Any]:
    """Plan (and with ``apply``, carry out) pruning of local sets, remote sets and WAL.

    ``store`` is a RemoteStore to prune as well (``backup.retention.remote``).
    Archived WAL is cleaned only when local sets were deleted and the archiving
    service is running; a stopped service is reported, never started.
    """
    project_dir = Path(project_dir).resolve()
    protected = protected_by_upgrades(project_dir)
    local = _plan_local(project_dir, policy, protected, read_back=apply, progress=progress)
    result: dict[str, Any] = {"applied": apply, "local": local.to_dict()}
    if store is not None:
        own = [row for row in store.list_backups() if row.get("own")]

        def is_whole(row: dict[str, Any]) -> bool:
            return not store.missing_files(str(row["backup_id"]))

        remote = _plan_checked(own, policy, protected, is_whole if apply else None, progress)
        result["remote"] = {**remote.to_dict(), "locked": {}}
    if not apply:
        return result
    result["local"]["deleted"] = apply_local(project_dir, local, progress)
    if store is not None:
        deleted = []
        for backup_id in result["remote"]["delete"]:
            progress(f"Deleting remote backup {backup_id}")
            kept = store.delete(backup_id)
            if kept:
                result["remote"]["locked"][backup_id] = kept
            else:
                deleted.append(backup_id)
        result["remote"]["deleted"] = deleted
    result["wal"] = _clean_wal(project_dir, list(local.keep), progress, stack)
    return result


def _clean_wal(
    project_dir: Path, kept: list[str], progress: Progress, stack: Any | None
) -> dict[str, Any]:
    from phlo.backup import capabilities, pitr
    from phlo.backup.stack import ComposeStack
    from phlo.config.project import runs_without_containers

    if stack is None and runs_without_containers(project_dir):
        return {}  # Only a database in a container archives its WAL.
    stack = stack or ComposeStack(project_dir)
    declared = capabilities.pitr_services(stack)
    if not declared:
        return {}
    oldest = oldest_needed_wal(project_dir, kept)
    running = set(stack.running_services())
    report: dict[str, Any] = {}
    for service, archive in declared.items():
        if service not in oldest:
            report[service] = "kept: no kept set has a base backup of it"
        elif service not in running:
            report[service] = "skipped: the service is not running"
        else:
            pitr.cleanup_archive(stack, service, archive, oldest[service], progress)
            report[service] = f"removed segments before {oldest[service]}"
    return report
