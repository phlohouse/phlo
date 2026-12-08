"""Recover a WAL-archiving PostgreSQL service to a moment (``phlo restore --to``).

Picks the newest base backup taken before the target from the project's
backup sets, unpacks it into an emptied data volume (keeping a copy of the old
one), and lets the server replay archived WAL up to the target before it is
promoted. See :mod:`phlo.backup.pitr` for what archiving captures.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phlo.backup import capabilities, engine, postgres, volumes
from phlo.backup.pitr import (
    _LAST_TX,
    _RECOVERY_KEYS,
    PitrError,
    Progress,
    _psql,
    _query_one,
    _relative_data_dir,
    _settings_script,
    _unpack_script,
    choose_base,
    data_mount,
    parse_time,
    recovery_settings,
    switch_and_wait,
)
from phlo.backup.stack import ComposeStack, StackError

_RECOVERY_TIMEOUT = 900


@dataclass(frozen=True, slots=True)
class PitrRestoreResult:
    """One finished point-in-time recovery."""

    service: str
    target_time: str
    backup_id: str
    kept_volumes: tuple[str, ...]
    restarted: tuple[str, ...]
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PitrPlan:
    """A checked point-in-time recovery: which base backup, volume and data directory."""

    service: str
    archive: str
    target: datetime
    backup_id: str
    set_dir: Path
    record: dict[str, Any]
    image: str
    volume_key: str
    volume: str
    relative_data_dir: str

    def to_dict(self) -> dict[str, Any]:
        """The plan as JSON-friendly data for the CLI preview."""
        return {
            "service": self.service,
            "target_time": self.target.isoformat(),
            "base_backup": self.backup_id,
            "base_finished_at": self.record.get("finished_at"),
            "volume": self.volume,
        }


def _declared_service(stack: ComposeStack, service: str | None) -> tuple[str, str]:
    declared = capabilities.pitr_services(stack)
    if not declared:
        raise PitrError(
            "no service archives WAL, so there is nothing to recover to a time. "
            "Turn it on with: phlo backup pitr enable"
        )
    if service is None:
        if len(declared) > 1:
            raise PitrError(f"name the service to recover: {', '.join(declared)}")
        service = next(iter(declared))
    if service not in declared:
        raise PitrError(f"service {service} does not archive WAL ({', '.join(declared)} do)")
    return service, declared[service]


def plan_recovery(
    project_dir: Path,
    target_time: str,
    *,
    service: str | None = None,
    stack: ComposeStack | None = None,
) -> PitrPlan:
    """Check a recovery to ``target_time`` can run and pick its base backup; changes nothing."""
    project_dir = Path(project_dir).resolve()
    stack = stack or ComposeStack(project_dir)
    service, archive = _declared_service(stack, service)
    target = parse_time(target_time)
    if target > datetime.now(UTC):
        raise PitrError(f"{target.isoformat()} is in the future")
    sets = []
    for row in engine.list_backups(project_dir):
        if row.get("readable"):
            path = Path(row["path"])
            manifest = json.loads((path / engine.MANIFEST_NAME).read_text(encoding="utf-8"))
            sets.append((str(row["backup_id"]), path, manifest))
    backup_id, set_dir, _ = choose_base(sets, service, target)
    verification = engine.verify_backup(set_dir)
    if not verification.ok or verification.manifest is None:
        raise PitrError(
            f"backup {backup_id}, the base for this recovery, failed verification:\n  "
            + "\n  ".join(verification.problems)
        )
    record = verification.manifest["parts"]["pitr"]["services"][service]
    spec = stack.model().services[service]
    image_major = postgres.image_major(spec.image)
    base_major = int(str(record["server_version"]).split(".", 1)[0])
    if image_major is not None and image_major != base_major:
        raise PitrError(
            f"the base backup is from PostgreSQL {base_major} but {service} now runs "
            f"{image_major}; a physical base backup only recovers into the same major version"
        )
    key, volume, mount_target = data_mount(stack, service, archive)
    return PitrPlan(
        service=service,
        archive=archive,
        target=target,
        backup_id=backup_id,
        set_dir=set_dir,
        record=record,
        image=spec.image or volumes.helper_image(stack),
        volume_key=key,
        volume=volume,
        relative_data_dir=_relative_data_dir(record["data_directory"], mount_target),
    )


def _unpack(stack: ComposeStack, plan: PitrPlan, progress: Progress) -> None:
    """Replace the data volume with the base backup plus recovery settings."""
    progress(f"Emptying {plan.service}'s data volume")
    users = stack.run([stack.engine, "ps", "-aq", "--filter", f"volume={plan.volume}"]).split()
    if users:
        stack.run([stack.engine, "rm", "--force", *(user.decode() for user in users)])
    stack.run([stack.engine, "volume", "rm", plan.volume])
    stack.create_volume(plan.volume_key, plan.volume)
    progress(f"Unpacking base backup from {plan.backup_id}")
    owner = plan.record["owner"]
    with (plan.set_dir / "pitr" / plan.record["file"]).open("rb") as handle:
        stack.helper(
            plan.volume,
            _unpack_script(plan.relative_data_dir, owner),
            image=plan.image,
            read_only=False,
            stdin=handle,
        )
    stack.helper(
        plan.volume,
        _settings_script(plan.relative_data_dir, owner),
        image=plan.image,
        read_only=False,
        stdin=recovery_settings(plan.archive, plan.target.isoformat()),
    )


def restore_to_time(
    project_dir: Path,
    plan: PitrPlan,
    *,
    restart: bool = True,
    progress: Progress = lambda _message: None,
    stack: ComposeStack | None = None,
) -> PitrRestoreResult:
    """Recover ``plan.service``'s databases to ``plan.target``; return the evidence."""
    project_dir = Path(project_dir).resolve()
    stack = stack or ComposeStack(project_dir)
    service = plan.service
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    with engine._project_lock(project_dir):
        running = stack.running_services()
        if service in running:
            progress(f"Archiving {service}'s current WAL segment")
            switch_and_wait(stack, service)
        if running:
            progress(f"Stopping {', '.join(running)}")
            stack.stop(running)
        copy = f"{plan.volume}-before-pitr-{stamp}".lower()
        engine._keep_copy(stack, plan.volume, copy, progress)
        _unpack(stack, plan, progress)
        progress(f"Replaying archived WAL up to {plan.target.isoformat()}")
        stack.up([service], wait=False)
        try:
            _wait_promoted(stack, service)
        except PitrError as exc:
            if service in stack.running_services():
                stack.stop([service])
            raise PitrError(
                f"{exc}\nNothing else was started. {service}'s previous data is kept in "
                f"volume {copy}."
            ) from exc
        _psql(stack, service, "".join(f"ALTER SYSTEM RESET {name};" for name in _RECOVERY_KEYS))
        _psql(stack, service, "SELECT pg_reload_conf();")
        evidence = {
            "timeline": int(
                _query_one(stack, service, "SELECT timeline_id FROM pg_control_checkpoint();")
            ),
            "last_transaction": _last_transaction(stack, service),
            "databases": _database_names(stack, service),
        }
        restarted: list[str] = []
        if restart and running:
            others = [name for name in running if name != service]
            if others:
                progress(f"Recreating {', '.join(others)}")
                stack.up(others)
            restarted = [service, *others] if service in running else others
        else:
            stack.stop([service])
    progress(f"Recovered {service} to {plan.target.isoformat()}")
    return PitrRestoreResult(
        service=service,
        target_time=plan.target.isoformat(),
        backup_id=plan.backup_id,
        kept_volumes=(copy,),
        restarted=tuple(restarted),
        evidence=evidence,
    )


def _wait_promoted(stack: ComposeStack, service: str) -> None:
    deadline = time.monotonic() + _RECOVERY_TIMEOUT
    while time.monotonic() < deadline:
        logs = _logs(stack, service)
        if "recovery ended before configured recovery target was reached" in logs:
            raise PitrError(
                "the WAL archive ends before the requested time, so PostgreSQL stopped; "
                "pick an earlier time"
            )
        try:
            if _query_one(stack, service, "SELECT pg_is_in_recovery();") == "f":
                return
        except StackError:
            pass
        time.sleep(2)
    raise PitrError(f"{service} did not finish recovery within {_RECOVERY_TIMEOUT}s")


def _logs(stack: ComposeStack, service: str) -> str:
    try:
        return stack.run(stack.compose_cmd("logs", "--no-color", service)).decode(
            "utf-8", errors="replace"
        )
    except StackError:
        return ""


def _last_transaction(stack: ComposeStack, service: str) -> str | None:
    matches = _LAST_TX.findall(_logs(stack, service))
    return matches[-1].strip() if matches else None


def _database_names(stack: ComposeStack, service: str) -> list[str]:
    output = _psql(
        stack,
        service,
        "SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY datname;",
    )
    return [name for name in output.splitlines() if name]
