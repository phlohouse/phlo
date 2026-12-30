"""Point-in-time recovery for PostgreSQL services that archive their WAL.

A service opts in by declaring ``phlo.backup.pitr: postgres-wal`` and an
archive directory (see :mod:`phlo.backup.capabilities`); the PostgreSQL
service does so when ``backup.pitr`` is on in ``phlo.yaml``. Its server then
copies every finished WAL segment into that directory, on a volume of its own.

Each backup set taken while archiving is on also holds a physical base backup
of the server (``pg_basebackup``, with the WAL it needs to be consistent). A
recovery to time T unpacks the newest base backup that finished before T into
an empty data volume and lets PostgreSQL replay the archive up to T, then
promotes it. The previous data directory is kept as a separate volume first.

Only the databases of that service move back in time. The object store and
other volumes stay as they are, so a recovered catalogue may name files that
snapshot expiry removed after T; recover to a moment within the snapshot
retention window.
"""

from __future__ import annotations

import re
import tarfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from phlo.backup import capabilities

if TYPE_CHECKING:
    from phlo.backup.stack import ComposeStack

Progress = Callable[[str], None]

_START_WAL = re.compile(r"^START WAL LOCATION: \S+ \(file ([0-9A-F]{24})\)$", re.MULTILINE)
_START_TIMELINE = re.compile(r"^START TIMELINE: (\d+)$", re.MULTILINE)
_WAL_NAME = re.compile(r"^[0-9A-F]{24}$")
# Archived segments are gzipped (``<segment>.gz``) by the service's archive_command.
_ARCHIVED = re.compile(r"^([0-9A-F]{24})\.gz$")
_LAST_TX = re.compile(r"last completed transaction was at log time ([0-9][0-9:. +\-]+)")
_RECOVERY_KEYS = ("restore_command", "recovery_target_time", "recovery_target_action")


class PitrError(RuntimeError):
    """Point-in-time recovery could not be done; the message says what to do."""


def _superuser(stack: ComposeStack, service: str) -> str:
    spec = stack.model().services[service]
    return spec.environment.get("POSTGRES_USER") or "postgres"


def _psql(stack: ComposeStack, service: str, sql: str, database: str = "postgres") -> str:
    args = ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-F", "\t"]
    args += ["-U", _superuser(stack, service), "-d", database]
    return stack.exec(service, args, stdin=sql.encode()).decode().strip("\n")


def _query_one(stack: ComposeStack, service: str, sql: str) -> str:
    return _psql(stack, service, sql).splitlines()[0].strip() if sql else ""


def data_mount(stack: ComposeStack, service: str, archive: str) -> tuple[str, str, str]:
    """The service's data volume: (compose key, engine name, mount target)."""
    model = stack.model()
    spec = model.services[service]
    for mount in spec.mounts:
        if mount.type == "volume" and mount.target != archive and mount.source in model.volumes:
            return mount.source, model.volumes[mount.source], mount.target
    raise PitrError(f"service {service} mounts no data volume")


def _backup_label(archive: Path) -> str:
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            if member.name.lstrip("./") == "backup_label":
                handle = tar.extractfile(member)
                if handle is not None:
                    return handle.read().decode("utf-8", errors="replace")
    raise PitrError(f"{archive.name} holds no backup_label; it is not a base backup")


def base_backups(stack: ComposeStack, destination: Path, progress: Progress) -> dict[str, Any]:
    """Take a base backup of every running WAL-archiving service; {} when none archive."""
    declared = capabilities.pitr_services(stack)
    if not declared:
        return {}
    running = set(stack.running_services())
    records: dict[str, Any] = {}
    for service, archive in declared.items():
        if service not in running:
            progress(f"Skipping a base backup of {service}: it is not running")
            continue
        if _query_one(stack, service, "SHOW archive_mode;") not in ("on", "always"):
            raise PitrError(
                f"{service} declares WAL archiving but its server does not archive yet. "
                f"Recreate it so it reads the setting: phlo services start --service {service}"
            )
        destination.mkdir(parents=True, exist_ok=True)
        progress(f"Taking a base backup of {service} for point-in-time recovery")
        file_name = f"{service}.base.tar.gz"
        with (destination / file_name).open("wb") as handle:
            stack.exec(
                service,
                [
                    "pg_basebackup",
                    "-U",
                    _superuser(stack, service),
                    "-D",
                    "-",
                    "-Ft",
                    "-z",
                    "-X",
                    "fetch",
                    "--checkpoint=fast",
                ],
                stdout=handle,
            )
        finished_at = _query_one(stack, service, "SELECT to_json(now())::text;").strip('"')
        label = _backup_label(destination / file_name)
        start_wal = _START_WAL.search(label)
        timeline = _START_TIMELINE.search(label)
        data_directory = _query_one(stack, service, "SHOW data_directory;")
        records[service] = {
            "file": file_name,
            "archive": archive,
            "server_version": _query_one(stack, service, "SHOW server_version;"),
            "data_directory": data_directory,
            "owner": stack.exec(service, ["stat", "-c", "%u:%g", data_directory]).decode().strip(),
            "start_wal": start_wal.group(1) if start_wal else None,
            "timeline": int(timeline.group(1)) if timeline else None,
            "finished_at": _utc(finished_at),
        }
    return {"services": records} if records else {}


def _utc(text: str) -> str:
    return parse_time(text).isoformat()


def parse_time(text: str) -> datetime:
    """Parse an ISO 8601 time; a time without an offset is taken as UTC."""
    raw = text.strip().replace(" ", "T", 1) if "T" not in text else text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise PitrError(f"{text!r} is not a time; use ISO 8601, e.g. 2026-12-08T14:30:00Z") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def archive_status(stack: ComposeStack, service: str, archive: str) -> dict[str, Any]:
    """What the WAL archive holds and whether the server is archiving successfully."""
    listing = stack.exec(service, ["ls", "-1", archive]).decode().split()
    segments = sorted(match.group(1) for name in listing if (match := _ARCHIVED.match(name)))
    size = stack.exec(service, ["du", "-sk", archive]).decode().split()
    row = _psql(
        stack,
        service,
        "SELECT coalesce(last_archived_wal, ''), coalesce(to_json(last_archived_time)::text, ''),"
        " failed_count, coalesce(last_failed_wal, '') FROM pg_stat_archiver;",
    ).split("\t")
    return {
        "service": service,
        "archive": archive,
        "archive_mode": _query_one(stack, service, "SHOW archive_mode;"),
        "segments": len(segments),
        "oldest_segment": segments[0] if segments else None,
        "newest_segment": segments[-1] if segments else None,
        "size_kb": int(size[0]) if size else 0,
        "last_archived_wal": row[0] or None,
        "last_archived_time": row[1].strip('"') or None,
        "failed_count": int(row[2]) if len(row) > 2 and row[2] else 0,
        "last_failed_wal": row[3] if len(row) > 3 and row[3] else None,
    }


def cleanup_archive(
    stack: ComposeStack, service: str, archive: str, oldest_needed: str, progress: Progress
) -> None:
    """Remove archived WAL that no kept base backup needs (older than ``oldest_needed``)."""
    if not _WAL_NAME.match(oldest_needed):
        raise PitrError(f"{oldest_needed!r} is not a WAL segment name")
    progress(f"Removing archived WAL of {service} older than {oldest_needed}")
    stack.exec(service, ["pg_archivecleanup", "-x", ".gz", archive, oldest_needed])


def switch_and_wait(stack: ComposeStack, service: str, *, timeout: float = 120) -> str:
    """Close the current WAL segment and wait until the archive has it."""
    segment = _query_one(stack, service, "SELECT pg_walfile_name(pg_switch_wal());")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        last = _query_one(
            stack, service, "SELECT coalesce(last_archived_wal, '') FROM pg_stat_archiver;"
        )
        # Compare timeline-independent positions (the last 16 hex digits).
        if last and _WAL_NAME.match(last) and last[8:] >= segment[8:]:
            return segment
        time.sleep(1)
    raise PitrError(
        f"{service} did not archive WAL segment {segment} within {int(timeout)}s; "
        "check `phlo backup pitr status` for archive failures"
    )


def choose_base(
    sets: list[tuple[str, Path, dict[str, Any]]], service: str, target: datetime
) -> tuple[str, Path, dict[str, Any]]:
    """The newest set whose base backup of ``service`` finished at or before ``target``."""
    candidates = []
    for backup_id, path, manifest in sets:
        record = ((manifest.get("parts") or {}).get("pitr") or {}).get("services", {}).get(service)
        if record and parse_time(record["finished_at"]) <= target:
            candidates.append((parse_time(record["finished_at"]), backup_id, path, manifest))
    if not candidates:
        raise PitrError(
            f"no backup set has a base backup of {service} taken before {target.isoformat()}. "
            "Point-in-time recovery reaches back only to the oldest base backup kept."
        )
    _, backup_id, path, manifest = max(candidates)
    return backup_id, path, manifest


def _relative_data_dir(data_directory: str, mount_target: str) -> str:
    data = PurePosixPath(data_directory)
    target = PurePosixPath(mount_target)
    if data != target and target not in data.parents:
        raise PitrError(
            f"the data directory {data_directory} is not inside the data volume ({mount_target})"
        )
    return data.relative_to(target).as_posix()


def _unpack_script(relative: str, owner: str) -> str:
    """Shell run in a helper on the empty data volume: unpack the base backup and own it."""
    data = "/volume" if relative == "." else f"/volume/{relative}"
    first = relative.split("/", 1)[0]
    chown_root = "/volume" if relative == "." else f"/volume/{first}"
    return (
        f"set -e; mkdir -p {data}; gunzip -c | tar -C {data} -xf -; "
        f"chown -R {owner} {chown_root}; chmod 700 {data}"
    )


def recovery_settings(archive_dir: str, target: str) -> bytes:
    """The settings that make the server replay the archive up to ``target``, then promote."""
    return (
        "\n# Point-in-time recovery (phlo restore --to); reset after promotion.\n"
        f"restore_command = 'test -f {archive_dir}/%f.gz && "
        f'gunzip -c {archive_dir}/%f.gz > "%p"\'\n'
        f"recovery_target_time = '{target}'\n"
        "recovery_target_action = 'promote'\n"
    ).encode()


def _settings_script(relative: str, owner: str) -> str:
    data = "/volume" if relative == "." else f"/volume/{relative}"
    return (
        f"set -e; cat >> {data}/postgresql.auto.conf; touch {data}/recovery.signal; "
        f"chown {owner} {data}/postgresql.auto.conf {data}/recovery.signal"
    )
