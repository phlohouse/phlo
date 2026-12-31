"""Create, verify, list and restore whole-lakehouse backups.

A backup is one directory, by default ``.phlo/backups/<id>/``, holding:

- ``postgres/``: roles plus a dump of every database (Nessie catalogue,
  Dagster, API and plugin databases);
- ``volumes/``: byte-exact archives of every other named volume (the object
  store with the lakehouse's data and Iceberg metadata, and optional services);
- ``project/``: generated secrets, env layers and runtime state files;
- ``manifest.json``: what was captured, image references per service, row
  counts and content digests used to verify the set and prove a restore.

A project without containers has only ``project/`` and the manifest: its tables
and databases are project files too (:mod:`phlo.backup.folder`).

Writers are stopped while a backup runs, so all parts describe one instant.
Restore is in place: it replaces the project's current state with the
backup's, then reconciles row counts and digests against the manifest.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets
import shutil
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phlo.backup import (
    capabilities,
    folder,
    pitr,
    postgres,
    project_files,
    settings_files,
    volumes,
)
from phlo.backup.errors import BackupError
from phlo.backup.folder import ProjectServices
from phlo.backup.stack import (
    HELPER_LABEL,
    POSTGRES_SERVICE,
    ComposeStack,
    StackError,
    project_name,
)
from phlo.config.project_file import settings_or_empty
from phlo.hosting.machine import on_host
from phlo.hostjobs import steps
from phlo.installed_packages import installed_phlo_packages
from phlo.plugins.compose.git_source import use_installed_phlo
from phlo.storage.home import catalogue_place, files_home

FORMAT = "phlo-backup"
FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
DEFAULT_DIR = Path(".phlo/backups")
_LOCK_NAME = ".phlo/backup.lock"
_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
# How long a backup waits for the services it stopped to answer again.
_READY_TIMEOUT = 300
_BROKEN_BEFORE_TIMEOUT = 60
_PART_DIRS = ("postgres", "volumes", "project")

Progress = Callable[[str], None]


class BackupBusy(BackupError):
    """Another backup or restore holds the project lock."""


@dataclass(frozen=True, slots=True)
class BackupResult:
    """One finished backup.

    ``warnings`` name what needs attention although the backup is complete,
    such as a restarted service that did not become ready.
    """

    backup_id: str
    path: Path
    manifest: dict[str, Any]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """The outcome of checking a backup's manifest and file digests."""

    backup_id: str
    path: Path
    ok: bool
    problems: tuple[str, ...] = ()
    manifest: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """One finished restore, with the reconciliation evidence."""

    backup_id: str
    path: Path
    restarted: tuple[str, ...]
    evidence: dict[str, Any] = field(default_factory=dict)
    # Such as a restarted service that did not answer in time.
    warnings: tuple[str, ...] = ()


def _noop(_message: str) -> None:
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _new_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


def _versions() -> dict[str, str]:
    return {name.lower(): version for name, version in installed_phlo_packages().items()}


@contextmanager
def project_lock(project_dir: Path) -> Generator[None, None, None]:
    lock_path = project_dir / _LOCK_NAME
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        try:
            _lock(handle.fileno())
        except _LockBusy as exc:
            raise BackupBusy(
                "another backup or restore is running for this project; wait for it to finish"
            ) from exc
        try:
            yield
        finally:
            _unlock(handle.fileno())


class _LockBusy(Exception):
    """Another process holds the project lock; other lock failures propagate as-is."""


# fcntl is POSIX-only; Windows takes the same exclusive, non-blocking lock through
# msvcrt. Importing either at module level would break `phlo` on the other OS.
if os.name == "nt":

    def _lock(fd: int) -> None:
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            # LK_NBLCK reports a held lock as EACCES (or EDEADLK after its retries).
            if exc.errno in (errno.EACCES, errno.EDEADLK):
                raise _LockBusy from exc
            raise

    def _unlock(fd: int) -> None:
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:

    def _lock(fd: int) -> None:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise _LockBusy from exc

    def _unlock(fd: int) -> None:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _restrict(path: Path) -> None:
    """Backups hold credentials: owner-only directories and files."""
    for root, dirs, files in os.walk(path):
        Path(root).chmod(0o700)
        for name in files:
            (Path(root) / name).chmod(0o600)
        for name in dirs:
            (Path(root) / name).chmod(0o700)


def _file_records(set_dir: Path) -> list[dict[str, Any]]:
    records = []
    for path in sorted(set_dir.rglob("*")):
        if path.is_file() and path.name != MANIFEST_NAME:
            records.append(
                {
                    "path": path.relative_to(set_dir).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )
    return records


def _writers(running: list[str]) -> list[str]:
    return [name for name in running if name != POSTGRES_SERVICE]


def create_backup(
    project_dir: Path,
    *,
    reason: str = "manual",
    target: Path | None = None,
    progress: Progress = _noop,
    stack: ComposeStack | None = None,
    online: bool = False,
    space_check: bool = True,
    services: ProjectServices | None = None,
    tables: Callable[[], list[str] | None] = lambda: None,
    restart: bool = True,
) -> BackupResult:
    """Back up the project's whole lakehouse and return the finished set.

    By default every running service except PostgreSQL is stopped for the
    duration so the databases, volumes and files describe one instant; exactly
    those services are started again afterwards, also when the backup fails.

    ``online`` keeps the stack serving: PostgreSQL is dumped first (each
    database is a consistent snapshot, and the catalogue fixes which table
    versions exist), then volumes and project files are copied. Only services
    that write copied state without declaring ``phlo.backup.online`` (and the
    services that depend on them) are stopped, and only while it is copied.
    Because data files are written before a catalogue commit refers to them,
    every table version in the dumped catalogue is in the copied object store.

    Before anything is stopped, the backup refuses to start when the target's
    disk has less free space than the data it would copy (``space_check``
    turns that off), and it removes what an interrupted earlier run left.

    ``services`` are the processes of a project without containers. Its backup
    is a copy of its files, always taken while they are stopped, and of the data
    of tools that run in containers beside them.

    ``tables`` lists the project's tables while its services still run, for the
    manifest; None says that nobody could tell, and changes nothing else.

    ``restart=False`` leaves the services stopped once the backup is made, for a caller that
    changes something next: nothing can then write what the backup does not hold. A backup
    that fails starts them again all the same.
    """
    project_dir = Path(project_dir).resolve()
    names = tables()
    if services is not None:
        return _back_up_folder(
            project_dir,
            services,
            reason,
            target,
            progress,
            online=online,
            space_check=space_check,
            tables=names,
            restart=restart,
        )
    stack = stack or ComposeStack(project_dir)
    backup_id = _new_id()
    root = Path(target).resolve() if target else project_dir / DEFAULT_DIR
    set_dir = root / backup_id
    staging = root / f".{backup_id}.partial"

    with project_lock(project_dir):
        model = stack.model()
        if POSTGRES_SERVICE not in model.services:
            raise BackupError("the project's Compose files define no postgres service")
        _make_root(project_dir, root, project_files.state_paths(stack))
        _remove_leftovers(stack, project_dir, progress)
        if space_check:
            _check_free_space(stack, root, progress)
        running = stack.running_services()
        started_postgres = POSTGRES_SERVICE not in running
        if online:
            stopped = capabilities.services_to_pause(
                stack,
                running,
                set(volumes.volumes_to_copy(stack)),
                project_files.state_paths(stack),
            )
        else:
            stopped = _writers(running)
        served = _serving(stack, stopped)
        staging.mkdir(mode=0o700)
        paused = False

        def start_them() -> None:
            _restart_after_backup(stack, stopped if paused else [], False, progress)

        with _undone_if_it_fails(staging, start_them if not restart else None):
            try:
                if stopped and not online:
                    steps.step("Stop what writes")
                    progress(f"Stopping writers: {', '.join(stopped)}")
                    # First, so that those already down start again when someone stops it here.
                    paused = True
                    stack.stop(stopped)
                steps.step("Copy the databases")
                if started_postgres:
                    progress("Starting postgres to dump it")
                    stack.up([POSTGRES_SERVICE])
                parts: dict[str, Any] = {}
                parts["postgres"] = postgres.dump(stack, staging / "postgres", progress)
                pitr_part = pitr.base_backups(stack, staging / "pitr", progress)
                if pitr_part:
                    parts["pitr"] = pitr_part
                if started_postgres:
                    stack.stop([POSTGRES_SERVICE])
                if stopped and online:
                    progress(f"Stopping while their state is copied: {', '.join(stopped)}")
                    paused = True
                    stack.stop(stopped)
                live = (
                    frozenset(
                        key
                        for key in volumes.volumes_to_copy(stack)
                        if not _volume_writers(stack, key) & set(stopped)
                    )
                    if online
                    else frozenset()
                )
                steps.step("Copy the services' data")
                parts["volumes"] = volumes.backup(stack, staging / "volumes", progress, live=live)
                steps.step("Copy settings and passwords")
                progress("Copying secrets and project state")
                parts["project"] = project_files.backup(
                    project_dir, project_files.state_paths(stack), staging / "project"
                )
            finally:
                again = stopped if paused and restart else []
                _restart_after_backup(stack, again, started_postgres, progress)

            manifest: dict[str, Any] = {
                **_manifest(backup_id, reason, stack.project_name, names),
                "mode": "online" if online else "offline",
                "paused_services": stopped,
                "images": {
                    name: spec.image for name, spec in sorted(model.services.items()) if spec.image
                },
                "running_services": running,
                "parts": parts,
            }
            outside = _object_store_outside_stack(project_dir)
            if outside:
                # The catalogue in this backup refers to table files the backup
                # does not hold; say where they are, so a restore can be checked.
                manifest["object_store_outside_stack"] = outside
            steps.step("Write down what is in it")
            _finish_set(staging, set_dir, manifest)
        # Still under the lock: another backup or restore would stop the
        # services this one is waiting for.
        silent = [service for service in stopped if service not in served]
        wait = paused and restart
        warnings = _wait_until_serving(stack, served, silent, progress) if wait else ()
    for warning in warnings:
        progress(warning)
    _say_what_is_elsewhere(outside, progress)
    progress(f"Backup {backup_id} written to {set_dir}")
    return BackupResult(backup_id=backup_id, path=set_dir, manifest=manifest, warnings=warnings)


def _make_root(project_dir: Path, root: Path, state: list[Path]) -> None:
    """Create the folder that holds the sets, for its owner alone.

    A folder that someone chose and that was there already keeps its permissions:
    other people may use it, and each set in it is closed by itself.
    """
    own = project_dir / DEFAULT_DIR
    if root != own and own not in root.parents:
        inside = [project_dir / ".phlo", *(project_dir / path for path in state)]
        if any(root == path or path in root.parents for path in inside):
            raise BackupError(
                f"{root} is part of what a backup copies, so each backup would hold the ones "
                f"before it. Choose a folder outside it, or leave out --target to use {DEFAULT_DIR}."
            )
    created = not root.exists()
    root.mkdir(parents=True, exist_ok=True)
    if created or root == own:
        root.chmod(0o700)


def _manifest(
    backup_id: str, reason: str, project: str, tables: list[str] | None
) -> dict[str, Any]:
    return {
        **({} if tables is None else {"tables": tables}),
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "backup_id": backup_id,
        "created_at": datetime.now(UTC).isoformat(),
        "reason": reason,
        "project": project,
        "phlo_versions": _versions(),
    }


def _finish_set(staging: Path, set_dir: Path, manifest: dict[str, Any]) -> None:
    """Record every file and give the set its name; until then it does not exist."""
    _restrict(staging)
    manifest["files"] = _file_records(staging)
    manifest_path = staging / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    manifest_path.chmod(0o600)
    staging.rename(set_dir)


def _say_what_is_elsewhere(files: str | None, progress: Progress) -> None:
    """Name what a restore finds as it is by then, and not as it is now."""
    if files:
        progress(_kept_outside(files))
    if (catalogue := catalogue_place()) and catalogue["place"]:
        progress(
            f"The catalogue of the tables is in {catalogue['place']} and is not in this backup. "
            "After a restore, the project uses it as it is then."
        )


def _kept_outside(location: str) -> str:
    return (
        f"Table files in {location} live outside the stack and are not in this backup; "
        "keep them with the bucket's own versioning or replication. Restoring this "
        "backup needs the bucket to still hold the files its catalogue refers to."
    )


def _back_up_folder(
    project_dir: Path,
    services: ProjectServices,
    reason: str,
    target: Path | None,
    progress: Progress,
    *,
    online: bool,
    space_check: bool,
    tables: list[str] | None,
    restart: bool,
) -> BackupResult:
    """A set of a project without containers: a copy of its files while nothing writes."""
    if online:
        raise BackupError(
            "a project without containers cannot be backed up while it runs. Leave out --online, "
            "and `backup.online` in phlo.yaml. Its services stop only while files are copied."
        )
    backup_id = _new_id()
    root = Path(target).resolve() if target else project_dir / DEFAULT_DIR
    set_dir = root / backup_id
    staging = root / f".{backup_id}.partial"
    with project_lock(project_dir):
        _make_root(project_dir, root, folder.state_paths(project_dir))
        _remove_unfinished(project_dir, progress)
        if space_check:
            tools = services.containers()
            in_volumes = list(volumes.volumes_to_copy(tools).values()) if tools else []
            _require_free_space(
                project_files.size_bytes(project_dir, folder.state_paths(project_dir))
                + (volumes.disk_usage(tools, in_volumes) if tools else 0),
                root,
            )
        staging.mkdir(mode=0o700)
        stopped = services.running_services()
        with _undone_if_it_fails(
            staging, None if restart else lambda: _start_again(services, stopped, progress)
        ):
            try:
                with folder.quiet(project_dir, services, progress):
                    steps.step("Copy tables, settings and passwords")
                    progress("Copying tables, secrets and project state")
                    parts = {
                        "project": project_files.backup(
                            project_dir, folder.state_paths(project_dir), staging / "project"
                        )
                    }
                    if tools := services.containers():
                        parts["volumes"] = volumes.backup(tools, staging / "volumes", progress)
            finally:
                warnings = _start_again(services, stopped, progress) if restart else ()
            manifest = {
                **_manifest(backup_id, reason, project_name(project_dir), tables),
                "containers": False,
                "mode": "offline",
                "paused_services": stopped,
                "images": {},
                "running_services": stopped,
                "parts": parts,
            }
            outside = _object_store_outside_stack(project_dir)
            if outside:
                manifest["object_store_outside_stack"] = outside
            steps.step("Write down what is in it")
            _finish_set(staging, set_dir, manifest)
    _say_what_is_elsewhere(outside, progress)
    progress(f"Backup {backup_id} written to {set_dir}")
    return BackupResult(backup_id=backup_id, path=set_dir, manifest=manifest, warnings=warnings)


@contextmanager
def _undone_if_it_fails(staging: Path, start: Callable[[], object] | None) -> Generator[None]:
    """Remove a backup that fails or is stopped half way, for half a backup is none.

    ``start`` starts the services that a finished backup would have left stopped.
    """
    try:
        yield
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        if start:
            start()
        raise


def _start_again(
    services: ProjectServices, stopped: list[str], progress: Progress
) -> tuple[str, ...]:
    """Start what was stopped. A service that will not start is a warning: the files are safe."""
    missing = sorted(set(stopped) - set(services.running_services()))
    if not missing:
        return ()
    steps.step("Start the services")
    progress(f"Starting {', '.join(missing)} again")
    try:
        services.start(missing)
    except StackError as exc:
        warning = f"The services did not all start again: {exc}. Run: phlo services start"
        progress(warning)
        return (warning,)
    return ()


# Room kept free beyond the estimate: the stack keeps writing logs and, online,
# data while the backup runs, and a full disk takes the container engine down.
_SPACE_MARGIN = 1024**3
_PARTIAL = re.compile(r"^\.\d{8}T\d{6}Z-[0-9a-f]{6}\.partial$")


def _human(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def _check_free_space(stack: ComposeStack, root: Path, progress: Progress) -> None:
    """Refuse to start a backup the target's disk cannot hold.

    The estimate is what the backup reads: every copied volume, PostgreSQL's
    data volume and the project's state files. Archives and dumps are
    compressed, so the backup itself is usually smaller.
    """
    progress("Checking free space for the backup")
    names = [*volumes.volumes_to_copy(stack).values(), *postgres.data_volumes(stack).values()]
    needed = volumes.disk_usage(stack, sorted(set(names))) + project_files.size_bytes(
        stack.project_dir, project_files.state_paths(stack)
    )
    _require_free_space(needed, root)


def _require_free_space(needed: int, root: Path) -> None:
    free = shutil.disk_usage(root).free
    if free < needed + _SPACE_MARGIN:
        raise BackupError(
            f"not enough free space at {root} for a backup: the lakehouse holds "
            f"{_human(needed)} and the disk has {_human(free)} free (a backup also "
            f"keeps {_human(_SPACE_MARGIN)} spare so the stack can keep running). Free "
            "space, write the backup to a bigger disk with --target, or remove old "
            "backups with `phlo backup prune --apply`. Nothing was stopped. "
            "--skip-space-check starts the backup anyway."
        )


def _remove_leftovers(stack: ComposeStack, project_dir: Path, progress: Progress) -> None:
    """Remove helper containers and unfinished sets an interrupted backup left.

    Runs under the project lock, so nothing removed belongs to a running
    backup. Unfinished sets are only removed from the project's own backup
    directory; a shared ``--target`` may hold another project's.
    """
    found = stack.run(
        [stack.engine, "ps", "-aq", "--filter", f"label={HELPER_LABEL}={stack.project_name}"]
    ).split()
    if found:
        progress(f"Removing {len(found)} helper container(s) an interrupted backup left")
        stack.run([stack.engine, "rm", "--force", *(item.decode() for item in found)])
    _remove_unfinished(project_dir, progress)


def _remove_unfinished(project_dir: Path, progress: Progress) -> None:
    own = project_dir / DEFAULT_DIR
    if own.is_dir():
        for path in own.iterdir():
            if path.is_dir() and not path.is_symlink() and _PARTIAL.match(path.name):
                progress(f"Removing unfinished backup {path.name}")
                shutil.rmtree(path, ignore_errors=True)


def _object_store_outside_stack(project_dir: Path) -> str | None:
    """Where table files are that no backup of the project copies, if any."""
    block = settings_or_empty(project_dir).get("object_store")
    if isinstance(block, dict) and isinstance(block.get("location"), str):
        return block["location"].strip() or None
    home = files_home()
    return home.url if home and not home.in_project and home.endpoint else None


def _volume_writers(stack: ComposeStack, key: str) -> set[str]:
    return {
        name
        for name, spec in stack.model().services.items()
        if any(m.type == "volume" and m.source == key and not m.read_only for m in spec.mounts)
    }


def steps_of_backup(*, running: bool, restart: bool = True) -> list[str]:
    """What a page shows of a backup of the whole stack, for an upgrade that makes one."""
    restart = restart and running
    return [
        *(["Stop what writes"] if running else []),
        *("Copy the databases", "Copy the services' data", "Copy settings and passwords"),
        *(["Start the services"] if restart else []),
        "Write down what is in it",
        *(["Wait until they answer"] if restart else []),
    ]


def _restart_after_backup(
    stack: ComposeStack, stopped: list[str], started_postgres: bool, progress: Progress
) -> None:
    if started_postgres and POSTGRES_SERVICE in stack.running_services():
        stack.stop([POSTGRES_SERVICE])
    if stopped:
        steps.step("Start the services")
        progress(f"Starting {', '.join(stopped)} again")
        stack.start(stopped)


def _serving(stack: ComposeStack, services: list[str]) -> list[str]:
    """Those that answer now. One that already did not is not waited for later."""
    if not services:
        return []
    try:
        silent = set(stack.wait_healthy(services, 0))
    except StackError:
        return services
    return [service for service in services if service not in silent]


def _wait_until_serving(
    stack: ComposeStack, services: list[str], silent: list[str], progress: Progress
) -> tuple[str, ...]:
    """Return once the restarted services answer again, so the next command works.

    ``silent`` did not answer before the backup: they are named, not waited for.
    The backup is already complete, so a slow service is returned as a warning, not raised.
    """
    steps.step("Wait until they answer")
    progress("Waiting for the restarted services to be ready")
    try:
        pending = stack.wait_healthy(services, _READY_TIMEOUT) if services else []
        still_silent = stack.wait_healthy(silent, 0) if silent else []
    except StackError as exc:
        return (f"The backup is complete, but the services could not be checked: {exc}",)
    warnings = []
    if pending:
        warnings.append(
            f"The backup is complete, but {', '.join(pending)} did not become ready within "
            f"{_READY_TIMEOUT // 60} minutes; check `phlo status`."
        )
    if still_silent:
        warnings.append(
            f"{', '.join(still_silent)} did not answer before the backup, and still does not; "
            "check `phlo status`."
        )
    return tuple(warnings)


def _wait_after_restore(
    stack: ComposeStack, restarted: list[str], served: list[str], progress: Progress
) -> tuple[str, ...]:
    """Return once the services answer again. The data is back by now, whatever they do.

    One that did not answer before the restore either gets less time.
    """
    if not restarted:
        return ()
    steps.step("Wait until they answer")
    progress("Waiting for the restarted services to be ready")
    groups = (
        ([name for name in restarted if name in served], _READY_TIMEOUT),
        ([name for name in restarted if name not in served], _BROKEN_BEFORE_TIMEOUT),
    )
    try:
        pending = [
            name
            for names, timeout in groups
            if names
            for name in stack.wait_healthy(names, timeout)
        ]
    except StackError as exc:
        return (f"Everything is back, but the services could not be checked: {exc}",)
    if not pending:
        return ()
    return (f"Everything is back, but not ready yet: {', '.join(pending)}. See `phlo status`.",)


def _apply_restore(
    stack: ComposeStack,
    project_dir: Path,
    set_dir: Path,
    parts: dict[str, Any],
    running: list[str],
    restart: bool,
    progress: Progress,
    fresh_postgres: bool = False,
) -> tuple[dict[str, object], dict[str, object], list[str]]:
    steps.step("Put settings and passwords back")
    progress("Restoring secrets and project state")
    project_files.restore(
        project_dir,
        set_dir / "project",
        settings_files.with_later_files(project_dir, parts["project"]),
    )
    # Re-read Compose now that the restored env layers are in place.
    stack.reload()
    steps.step("Put the services' data back")
    restored_volumes = volumes.restore(stack, set_dir / "volumes", parts["volumes"], progress)
    if fresh_postgres:
        _empty_postgres_data(stack, progress)
    steps.step("Put the databases back")
    progress("Starting postgres")
    stack.up([POSTGRES_SERVICE])
    restored_pg = postgres.restore(stack, set_dir / "postgres", parts["postgres"], progress)
    problems = [
        *project_files.reconcile(project_dir, parts["project"]),
        *volumes.reconcile(parts["volumes"], restored_volumes),
        *postgres.reconcile(parts["postgres"], restored_pg),
    ]
    if problems:
        stack.stop([POSTGRES_SERVICE])
        raise BackupError(
            "restore finished but does not match the backup; services were left "
            "stopped:\n  " + "\n  ".join(problems)
        )
    use_installed_phlo(project_dir / ".phlo")
    if restart and running:
        steps.step("Start the services")
        progress(f"Recreating {', '.join(running)}")
        try:
            stack.up(running, wait=False)
        except StackError as exc:
            raise BackupError(
                f"everything is back from the backup, but not every service started: {exc}\n"
                "Start them with `phlo services start`."
            ) from exc
        return restored_pg, restored_volumes, running
    stack.stop([POSTGRES_SERVICE])
    return restored_pg, restored_volumes, []


def resolve_backup(project_dir: Path, backup: str | Path) -> Path:
    """Turn a backup id (under .phlo/backups) or a path into the set directory."""
    candidate = Path(backup)
    if isinstance(backup, str) and _ID_PATTERN.match(backup):
        candidate = Path(project_dir).resolve() / DEFAULT_DIR / backup
    candidate = candidate.resolve()
    if not (candidate / MANIFEST_NAME).is_file():
        raise BackupError(f"no backup found at {candidate}")
    return candidate


def verify_backup(path: Path) -> VerifyResult:
    """Check the manifest and every file's size and digest; never mutates."""
    set_dir = Path(path).resolve()
    manifest_path = set_dir / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return VerifyResult(set_dir.name, set_dir, False, ("manifest.json is missing or corrupt",))
    problems: list[str] = []
    if manifest.get("format") != FORMAT or manifest.get("format_version") != FORMAT_VERSION:
        problems.append(
            f"unsupported backup format {manifest.get('format')!r} "
            f"version {manifest.get('format_version')!r}"
        )
    backup_id = str(manifest.get("backup_id") or "")
    if backup_id != set_dir.name:
        problems.append("the directory name does not match the manifest's backup id")
    parts = manifest.get("parts") or {}
    needed_parts = _PART_DIRS if manifest.get("containers", True) else ("project",)
    for part in needed_parts:
        if part not in parts:
            problems.append(f"the backup has no {part} part")
    declared: dict[str, dict[str, Any]] = {}
    for record in manifest.get("files") or []:
        declared[str(record.get("path"))] = record
    for relative, record in sorted(declared.items()):
        file_path = set_dir / relative
        if file_path.is_symlink() or set_dir not in file_path.resolve().parents:
            problems.append(f"{relative} is not a plain file inside the backup")
            continue
        if not file_path.is_file():
            problems.append(f"{relative} is missing")
            continue
        if file_path.stat().st_size != record.get("size") or _sha256(file_path) != record.get(
            "sha256"
        ):
            problems.append(f"{relative} is damaged (size or digest differs)")
    on_disk = {
        p.relative_to(set_dir).as_posix()
        for p in set_dir.rglob("*")
        if (p.is_file() or p.is_symlink()) and p.name != MANIFEST_NAME
    }
    for extra in sorted(on_disk - set(declared)):
        problems.append(f"{extra} is not listed in the manifest")
    for part, needed in _referenced_files(parts).items():
        for relative in needed:
            if relative not in declared:
                problems.append(f"the {part} part refers to {relative}, which is not in the set")
    return VerifyResult(backup_id or set_dir.name, set_dir, not problems, tuple(problems), manifest)


def _referenced_files(parts: dict[str, Any]) -> dict[str, list[str]]:
    needed: dict[str, list[str]] = {}
    if pg := parts.get("postgres"):
        needed["postgres"] = [
            f"postgres/{pg.get('globals', '')}",
            *(f"postgres/{record.get('file')}" for record in (pg.get("databases") or {}).values()),
        ]
    needed["volumes"] = [
        f"volumes/{record.get('file')}"
        for record in ((parts.get("volumes") or {}).get("volumes") or {}).values()
        if record.get("present")
    ]
    needed["project"] = [f"project/{(parts.get('project') or {}).get('file', '')}"]
    pitr_services = ((parts.get("pitr") or {}).get("services") or {}).values()
    if pitr_services:
        needed["pitr"] = [f"pitr/{record.get('file')}" for record in pitr_services]
    return needed


def list_backups(project_dir: Path) -> list[dict[str, Any]]:
    """Return the backups under ``.phlo/backups``, newest first, without verifying digests."""
    root = Path(project_dir).resolve() / DEFAULT_DIR
    if not root.is_dir():
        return []
    rows = []
    for set_dir in sorted(root.iterdir(), reverse=True):
        manifest_path = set_dir / MANIFEST_NAME
        if not set_dir.is_dir() or not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows.append({"backup_id": set_dir.name, "path": str(set_dir), "readable": False})
            continue
        size = sum(int(record.get("size") or 0) for record in manifest.get("files") or [])
        rows.append(
            {
                "backup_id": manifest.get("backup_id", set_dir.name),
                "path": str(set_dir),
                "created_at": manifest.get("created_at"),
                "reason": manifest.get("reason"),
                "mode": manifest.get("mode", "offline"),
                "pitr_base": sorted(
                    ((manifest.get("parts") or {}).get("pitr") or {}).get("services") or {}
                ),
                "phlo_version": (manifest.get("phlo_versions") or {}).get("phlo"),
                "size_bytes": size,
                "tables": manifest.get("tables"),
                "has_settings": settings_files.held_by(
                    (manifest.get("parts") or {}).get("project") or {}
                ),
                "readable": True,
            }
        )
    return rows


def restore_backup(
    project_dir: Path,
    backup: str | Path,
    *,
    confirm: str,
    restart: bool = True,
    progress: Progress = _noop,
    stack: ComposeStack | None = None,
    fresh_postgres: bool = False,
    services: ProjectServices | None = None,
) -> RestoreResult:
    """Replace the project's lakehouse state with ``backup``, in place.

    ``confirm`` must equal the backup id. The backup is verified first. Every
    service is stopped; secrets and project files, volumes and databases are
    restored; row counts and content digests are reconciled against the
    manifest. With ``restart`` the services that were running are recreated so
    they read the restored secrets; otherwise the stack is left stopped.

    ``fresh_postgres`` empties PostgreSQL's data volume first, so a server of
    the backup's major version initialises it again (undoing a major upgrade,
    whose data directory the older server cannot read).

    ``services`` are the processes of a project without containers.
    """
    project_dir = Path(project_dir).resolve()
    set_dir = resolve_backup(project_dir, backup)
    verification = verify_backup(set_dir)
    if not verification.ok or verification.manifest is None:
        raise BackupError(
            "the backup failed verification and was not restored:\n  "
            + "\n  ".join(verification.problems)
        )
    manifest = verification.manifest
    backup_id = str(manifest["backup_id"])
    if confirm != backup_id:
        raise BackupError(
            f"restore replaces this project's data with backup {backup_id}; "
            f"confirm with the backup id {backup_id}"
        )
    if bool(manifest.get("containers", True)) != (services is None):
        raise BackupError(
            "this backup is of a project that "
            + ("runs in" if services is not None else "runs without")
            + " containers, and this one does not. Restore it in a project of its own kind."
        )
    parts = manifest["parts"]
    project_files.check_restorable(project_dir, set_dir / "project", parts["project"])
    if problem := project_files.unopenable_secrets(
        set_dir / "project", parts["project"], project_dir
    ):
        raise BackupError(f"{problem} Nothing was changed.")
    if services is not None:
        return _restore_folder(project_dir, set_dir, manifest, services, restart, progress)
    with project_lock(project_dir):
        stack = stack or ComposeStack(project_dir)
        running = stack.running_services()
        served = _serving(stack, running)
        settings_before = settings_files.contents(project_dir)
        steps.no_way_back()
        if running:
            steps.step("Stop the services")
            progress(f"Stopping {', '.join(running)}")
            stack.stop(running)
        try:
            restored_pg, restored_volumes, restarted = _apply_restore(
                stack, project_dir, set_dir, parts, running, restart, progress, fresh_postgres
            )
        except (StackError, OSError, RuntimeError) as exc:
            if isinstance(exc, BackupError):
                raise
            raise BackupError(
                f"restore of {backup_id} failed partway and services were left stopped: {exc}\n"
                "Fix the cause and run the same restore again; it replaces everything "
                "from the backup each time."
            ) from exc
        warnings = _wait_after_restore(stack, restarted, served, progress)
        if restarted and settings_files.contents(project_dir) != settings_before:
            warnings += (
                "The settings are back as they were then. Run `phlo services start` so that "
                "every service uses them.",
            )
    for warning in warnings:
        progress(warning)
    progress(f"Restored backup {backup_id}")
    return RestoreResult(
        backup_id=backup_id,
        path=set_dir,
        restarted=tuple(restarted),
        evidence={"postgres": restored_pg, "volumes": restored_volumes},
        warnings=warnings,
    )


def _restore_folder(
    project_dir: Path,
    set_dir: Path,
    manifest: dict[str, Any],
    services: ProjectServices,
    restart: bool,
    progress: Progress,
) -> RestoreResult:
    backup_id = str(manifest["backup_id"])
    part = manifest["parts"]["project"]
    in_volumes = manifest["parts"].get("volumes")
    with project_lock(project_dir):
        try:
            with folder.quiet(project_dir, services, progress) as running:
                steps.step("Put tables, settings and passwords back")
                progress("Putting tables, secrets and project state back")
                done = folder.restore(project_dir, set_dir, part)
                problems = project_files.reconcile(project_dir, part)
                # The Compose file is back by now, so this finds the tools of the backup.
                if in_volumes and (tools := services.containers()):
                    restored = volumes.restore(tools, set_dir / "volumes", in_volumes, progress)
                    problems += volumes.reconcile(in_volumes, restored)
                elif in_volumes:
                    problems.append("the data of its tools has no Compose file to go with")
                if problems:
                    raise BackupError(
                        f"restore of {backup_id} did not match the backup:\n  "
                        + "\n  ".join(problems)
                    )
                if on_host(project_dir) and folder.keep_version(project_dir, done):
                    progress("The settings stay those of the version that is live here")
        except (OSError, RuntimeError) as exc:
            if isinstance(exc, BackupError):
                raise
            raise BackupError(
                f"restore of {backup_id} failed partway and services were left stopped: {exc}\n"
                "Fix the cause and run the same restore again; it replaces everything "
                "from the backup each time."
            ) from exc
        restarted = running if restart else []
        warnings = _start_again(services, restarted, progress)
    progress(f"Restored backup {backup_id}")
    return RestoreResult(
        backup_id=backup_id,
        path=set_dir,
        restarted=tuple(restarted),
        evidence={"files": len(part.get("paths") or [])},
        warnings=warnings,
    )


def _empty_postgres_data(stack: ComposeStack, progress: Progress) -> None:
    """Remove PostgreSQL's container and data volumes so the next start initialises them."""
    progress("Removing PostgreSQL's data volume so its server initialises it again")
    for name in postgres.data_volumes(stack).values():
        if not stack.volume_exists(name):
            continue
        # Every container that mounts it, running or not (a volume-setup job too).
        users = stack.run([stack.engine, "ps", "-aq", "--filter", f"volume={name}"]).split()
        if users:
            stack.run([stack.engine, "rm", "--force", *(user.decode() for user in users)])
        stack.run([stack.engine, "volume", "rm", name])


def _keep_copy(stack: ComposeStack, name: str, copy: str, progress: Progress) -> None:
    """Copy volume ``name`` into a new, unlabelled volume ``copy`` (Compose never removes it)."""
    if stack.volume_exists(copy):
        raise BackupError(f"volume {copy} already exists; remove it or keep it, then try again")
    progress(f"Keeping the previous PostgreSQL data as volume {copy}")
    stack.run([stack.engine, "volume", "create", copy])
    stack.run(
        [
            *stack.helper_run_args(),
            "--entrypoint",
            "sh",
            "-v",
            f"{name}:/from:ro",
            "-v",
            f"{copy}:/to",
            volumes.helper_image(stack),
            "-c",
            "cp -a /from/. /to/",
        ],
        timeout=3600,
    )


def replace_postgres_data(
    project_dir: Path,
    backup: str | Path,
    *,
    progress: Progress = _noop,
    stack: ComposeStack | None = None,
) -> dict[str, Any]:
    """Load ``backup``'s databases into a freshly initialised PostgreSQL data volume.

    This is how a PostgreSQL major-version upgrade moves data: the new server
    cannot read the old data directory, so the stack's current PostgreSQL
    image initialises an empty one and the backup's dumps (taken from the old
    server) are restored into it, then reconciled by row count. Only
    PostgreSQL changes; project files and other volumes are left as they are.
    The stack must be stopped. The previous data directory is first copied to
    a volume named ``<volume>-before-<backup id>``, which nothing removes.
    """
    project_dir = Path(project_dir).resolve()
    set_dir = resolve_backup(project_dir, backup)
    verification = verify_backup(set_dir)
    if not verification.ok or verification.manifest is None:
        raise BackupError(
            "the backup failed verification, so PostgreSQL's data was not replaced:\n  "
            + "\n  ".join(verification.problems)
        )
    manifest = verification.manifest
    backup_id = str(manifest["backup_id"])
    evidence = manifest["parts"]["postgres"]
    with project_lock(project_dir):
        stack = stack or ComposeStack(project_dir)
        running = stack.running_services()
        if running:
            raise BackupError(
                f"stop the stack before replacing PostgreSQL's data ({', '.join(running)} running)"
            )
        kept = []
        for name in postgres.data_volumes(stack).values():
            if stack.volume_exists(name):
                copy = f"{name}-before-{backup_id}".lower()
                _keep_copy(stack, name, copy, progress)
                kept.append(copy)
        try:
            _empty_postgres_data(stack, progress)
            progress("Starting PostgreSQL on an empty data volume")
            stack.up([POSTGRES_SERVICE])
            version = postgres.server_version(stack)
            restored = postgres.restore(stack, set_dir / "postgres", evidence, progress)
            problems = postgres.reconcile(evidence, restored)
        except (StackError, OSError, RuntimeError) as exc:
            raise BackupError(
                f"loading backup {backup_id} into the new PostgreSQL failed: {exc}\n"
                f"The previous data is kept in {', '.join(kept) or 'no volume'}."
            ) from exc
        finally:
            if POSTGRES_SERVICE in stack.running_services():
                stack.stop([POSTGRES_SERVICE])
        if problems:
            raise BackupError(
                "the new PostgreSQL does not match the backup:\n  " + "\n  ".join(problems)
            )
    progress(f"PostgreSQL {version} holds backup {backup_id}")
    return {
        "backup_id": backup_id,
        "from_version": evidence.get("server_version"),
        "to_version": version,
        "kept_volumes": kept,
        "databases": restored,
    }


__all__ = [
    "BackupError",
    "BackupResult",
    "RestoreResult",
    "StackError",
    "VerifyResult",
    "create_backup",
    "list_backups",
    "replace_postgres_data",
    "resolve_backup",
    "restore_backup",
    "verify_backup",
]
