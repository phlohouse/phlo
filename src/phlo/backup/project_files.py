"""Back up the project files the stack owns: secrets, env layers and runtime state.

Secrets are the generated credentials, under ``.phlo/secrets/`` or encrypted
in ``.phlo/secrets.sops.env``, and the env layers Compose reads; the data volumes were initialised with those values, so
they always travel with the data. Secrets held by a secret manager stay there:
the backup records the manager's version of them, and a restore puts that
version back. Runtime state is every directory inside the
project that a service mounts read-write (Observatory settings, API state,
uploads, notebooks and their runs, and so on), the record of the changes that
went live (:mod:`phlo.changes`), plus the directories a service
declares with the ``phlo.backup.state`` label (an engine's state inside the
project mount), found from the resolved Compose model rather than a fixed list
so optional services are covered too.
The project's settings and access rules travel with it too
(:mod:`phlo.backup.settings_files`).
Generated configuration (files recorded in ``.phlo/upgrade-baseline.json``),
logs, tool caches and tool state (``.cache`` and ``.local`` directories) and the
backups themselves are left out.
"""

from __future__ import annotations

import json
import os
import shutil
import tarfile
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from phlo.backup import settings_files
from phlo.backup.capabilities import declared_state_paths
from phlo.backup.errors import BackupError
from phlo.backup.fast_gzip import FastGzipFile
from phlo.backup.stack import ComposeStack
from phlo.cache_folders import is_cache
from phlo.changes.records import DONE as CHANGES_DONE
from phlo.config import age_keys, project_secrets, sops_dotenv
from phlo.config.layout import project_env_paths
from phlo.config.project_secrets import ENCRYPTED_SECRETS_FILE
from phlo.hostjobs.store import REQUESTS as HOST_REQUESTS
from phlo.logging import get_logger
from phlo.project_layout import DOMAINS

logger = get_logger(__name__)

ARCHIVE_NAME = "files.tar.gz"
_BASELINE = Path(".phlo/upgrade-baseline.json")
# Observatory may write in the domains, but the code there belongs in git: a restore must
# not put an older version of a model or pipeline over what somebody wrote since.
_EXCLUDED = (Path(".phlo/logs"), Path(".phlo/backups"), Path(DOMAINS))
_SECRETS_DIR = Path(".phlo/secrets")
_ENCRYPTED_SECRETS = Path(".phlo") / ENCRYPTED_SECRETS_FILE
PERSONAL_COMPOSE = (Path(".phlo/overrides/compose.yaml"), Path(".phlo/compose.local.yaml"))
# Tool caches and tool state inside a mounted directory are not project state.
# Containers that run as root leave them root-owned where the operator cannot
# remove them (0.18's uv cache in .phlo/dagster/.cache, uv's credentials store in
# .phlo/dagster/.local/share/uv), so restore leaves them where they are instead
# of failing on them.
_TOOL_DIRS = frozenset({".cache", ".local"})
# Where a restore unpacks, and what it calls what it replaces, until it is done.
# Neither is ever backed up.
_STAGING = Path(".phlo/restore.tmp")
_ASIDE = ".before-restore.tmp"
_SPARE_BYTES = 64 * 1024**2


def _state(project_dir: Path) -> Callable[[tarfile.TarInfo], tarfile.TarInfo | None]:
    def keep(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
        path = Path(member.name)
        # A request that waited for the host then must not run when the backup comes back.
        if HOST_REQUESTS in path.parents or _TOOL_DIRS.intersection(path.parts):
            return None
        if path.name.endswith(_ASIDE) or not (member.isreg() or member.isdir() or _is_link(member)):
            return None  # What an interrupted restore left, or a pipe or device: no file to keep.
        if member.isdir() and is_cache(project_dir / path):
            return None
        if problem := _unrestorable(member, project_dir):
            raise BackupError(
                f"{path} could not be restored from a backup: {problem}. Links may only lead to "
                "places inside the project, by a relative path. Replace it with the file or "
                "folder it leads to, or move it out of the project's state."
            )
        return member

    return keep


def _is_link(member: tarfile.TarInfo) -> bool:
    return member.issym() or member.islnk()


def _generated_files(project_dir: Path) -> set[Path]:
    path = project_dir / _BASELINE
    if not path.is_file():
        return set()
    try:
        files = json.loads(path.read_text(encoding="utf-8")).get("files") or {}
    except (OSError, ValueError):
        return set()
    return {Path(name) for name in files}


def _overlaps(candidate: Path, other: Path) -> bool:
    return candidate == other or other in candidate.parents or candidate in other.parents


def state_paths(stack: ComposeStack) -> list[Path]:
    """Return project-relative paths to back up, sorted, without overlaps."""
    project_dir = stack.project_dir
    generated = _generated_files(project_dir)
    # Containers mount what the host did with each change read-only, so no mount names it.
    paths: set[Path] = {_SECRETS_DIR, _ENCRYPTED_SECRETS, CHANGES_DONE}
    for env_path in project_env_paths(stack.phlo_dir):
        paths.add(env_path.relative_to(project_dir))
    paths.update(settings_files.paths(project_dir))
    # Personal Compose overrides are git-ignored, so only a backup keeps them.
    paths.update(PERSONAL_COMPOSE)
    for service in stack.model().services.values():
        for declared in declared_state_paths(service):
            if not any(_overlaps(declared, excluded) for excluded in _EXCLUDED):
                paths.add(declared)
        for mount in service.mounts:
            if mount.type != "bind" or mount.read_only:
                continue
            # Normalise without following links so a symlinked path is seen,
            # and refused, rather than silently swapped for its target.
            source = Path(os.path.normpath(mount.source))
            try:
                relative = source.relative_to(project_dir)
            except ValueError:
                continue
            if relative == Path():
                continue
            if any(_overlaps(relative, excluded) for excluded in _EXCLUDED):
                continue
            if any(relative == file or relative in file.parents for file in generated):
                continue
            paths.add(relative)
    # Keep the outermost path when one contains another.
    ordered = sorted(paths, key=lambda item: (len(item.parts), item.as_posix()))
    kept: list[Path] = []
    for path in ordered:
        if not any(parent in path.parents for parent in kept):
            kept.append(path)
    return sorted(kept, key=lambda item: item.as_posix())


def size_bytes(project_dir: Path, paths: Iterable[Path]) -> int:
    """Bytes of the files a backup of the project's state would archive."""
    total = 0
    for relative in paths:
        absolute = project_dir / relative
        if absolute.is_symlink() or not absolute.exists():
            continue
        if absolute.is_file():
            total += absolute.stat().st_size
            continue
        for root, dirs, files in os.walk(absolute):
            dirs[:] = [
                name for name in dirs if name not in _TOOL_DIRS and not is_cache(Path(root) / name)
            ]
            for name in files:
                try:
                    total += (Path(root) / name).lstat().st_size
                except OSError:
                    continue
    return total


def backup(project_dir: Path, paths: Iterable[Path], destination: Path) -> dict[str, Any]:
    """Archive the project's secrets and runtime state; return the evidence."""
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / ARCHIVE_NAME
    recorded: list[dict[str, Any]] = []
    with FastGzipFile(archive) as packed, tarfile.open(fileobj=packed, mode="w|") as tar:
        for relative in paths:
            absolute = project_dir / relative
            if absolute.is_symlink():
                raise BackupError(
                    f"refusing to back up symlinked project path {relative}: a backup "
                    "does not follow links. Put the folder itself there, or mount the other disk there."
                )
            if not absolute.exists():
                recorded.append({"path": relative.as_posix(), "kind": "absent"})
                continue
            kind = "dir" if absolute.is_dir() else "file"
            tar.add(
                absolute, arcname=relative.as_posix(), recursive=True, filter=_state(project_dir)
            )
            recorded.append({"path": relative.as_posix(), "kind": kind})
    evidence: dict[str, Any] = {"file": ARCHIVE_NAME, "paths": recorded}
    held = project_secrets.secrets_revision(project_dir / ".phlo")
    if held is not None:
        evidence["secrets_provider"] = held
    return evidence


def _unrestorable(member: tarfile.TarInfo, root: Path) -> str | None:
    """Why extracting ``member`` under ``root`` would be refused, or None."""
    try:
        tarfile.data_filter(member, str(root))
    except tarfile.FilterError as exc:
        return str(exc)
    return None


def _contains_cache(path: Path) -> bool:
    return any(found.is_dir() for name in _TOOL_DIRS for found in path.rglob(name))


def _targets(project_dir: Path, evidence: dict[str, Any]) -> dict[Path, str]:
    """Where each recorded path goes, with what it was; refuses one outside the project."""
    found: dict[Path, str] = {}
    for entry in evidence.get("paths") or []:
        relative = Path(str(entry["path"]))
        target = (project_dir / relative).resolve()
        if project_dir not in target.parents:
            raise BackupError(
                f"{relative} would be put back outside the project. Is it a link to another "
                "place? Put a folder there instead, then restore again. Nothing was changed."
            )
        found[project_dir / relative] = str(entry["kind"])
    return found


def check_restorable(project_dir: Path, source: Path, evidence: dict[str, Any]) -> None:
    """Refuse a restore that could not finish, while nothing has been changed yet."""
    project_dir = project_dir.resolve()
    _targets(project_dir, evidence)
    recorded = [Path(str(entry["path"])) for entry in evidence.get("paths") or []]
    needed = 0
    try:
        with tarfile.open(source / ARCHIVE_NAME, "r:gz") as tar:
            for member in tar:
                path = Path(member.name)
                if not any(path == one or one in path.parents for one in recorded):
                    raise BackupError(
                        f"the backup holds {path}, which it does not list. Nothing was changed."
                    )
                if problem := _unrestorable(member, project_dir / _STAGING):
                    raise BackupError(
                        f"the backup's {path} cannot be put back: {problem}. Nothing was changed."
                    )
                needed += member.size if member.isreg() else 0
    except (tarfile.TarError, OSError, EOFError, zlib.error) as exc:
        raise BackupError(
            f"the backup's project files cannot be read: {exc}. Nothing was changed."
        ) from exc
    free = shutil.disk_usage(project_dir).free
    if free < needed + _SPARE_BYTES:
        raise BackupError(
            f"not enough free space in {project_dir}: the backup's files need "
            f"{needed / 1024**2:,.0f} MB beside the current ones, which are kept until the new "
            f"ones are in place, and {free / 1024**2:,.0f} MB is free. Nothing was changed."
        )


class _Swap:
    """Replace paths one by one, able to put all of them back until it is finished."""

    def __init__(self) -> None:
        self._aside: list[tuple[Path, Path]] = []
        self._placed: list[Path] = []

    def replace(self, target: Path, new: Path | None) -> None:
        """Make ``target`` what ``new`` is, or nothing; tool folders inside it stay."""
        if target.is_dir() and not target.is_symlink():
            if new is not None and new.is_dir() and not new.is_symlink():
                self._replace_contents(target, new)
                return
            if _contains_cache(target):
                self._replace_contents(target, None)
                if new is None:
                    return
        if target.is_symlink() or target.exists():
            self._set_aside(target)
        if new is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            self._placed.append(target)
            shutil.move(new, target)

    def _replace_contents(self, target: Path, new: Path | None) -> None:
        wanted = {child.name: child for child in new.iterdir()} if new is not None else {}
        for name in sorted({child.name for child in target.iterdir()} | set(wanted)):
            if name not in _TOOL_DIRS:
                self.replace(target / name, wanted.get(name))

    def _set_aside(self, path: Path) -> None:
        # Beside it: on the same disk, and a folder another user owns can be renamed there.
        aside = path.with_name(f".{path.name}{_ASIDE}")
        while aside.is_symlink() or aside.exists():
            aside = aside.with_name(f".{aside.name}")
        path.rename(aside)
        self._aside.append((path, aside))

    def undo(self) -> None:
        """Put back everything that was there."""
        for path in reversed(self._placed):
            _remove(path)
        for path, aside in reversed(self._aside):
            aside.rename(path)

    def finish(self) -> None:
        """Delete what was replaced."""
        for _path, aside in self._aside:
            try:
                _remove(aside)
            except OSError as exc:
                logger.warning("restore_leftover_not_deleted", path=str(aside), error=str(exc))


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def restore(project_dir: Path, source: Path, evidence: dict[str, Any]) -> None:
    """Make each recorded path hold exactly what the backup holds.

    The files are unpacked beside the current ones, which stay until all of the
    new ones are in place. When anything fails, the current ones are put back.
    """
    project_dir = project_dir.resolve()
    targets = _targets(project_dir, evidence)
    if project_dir / _ENCRYPTED_SECRETS not in targets:
        # A backup from before encryption keeps its secrets in .phlo/secrets/;
        # an encrypted file left beside them would hold the wrong credentials.
        targets[project_dir / _ENCRYPTED_SECRETS] = "absent"
    staging = project_dir / _STAGING
    _remove(staging)
    staging.mkdir(parents=True, mode=0o700)
    swap = _Swap()
    try:
        with tarfile.open(source / ARCHIVE_NAME, "r:gz") as tar:
            tar.extractall(staging, filter="data")
        for target, kind in targets.items():
            new = staging / target.relative_to(project_dir)
            swap.replace(target, new if kind != "absent" and new.exists() else None)
        held = evidence.get("secrets_provider")
        if held:
            project_secrets.restore_secrets_revision(project_dir / ".phlo", held)
    except (OSError, RuntimeError, tarfile.TarError, EOFError, zlib.error) as exc:
        swap.undo()
        raise BackupError(
            f"the project's files could not be put back: {exc}. "
            "They are as they were before the restore, and services are stopped: "
            "start them with `phlo services start`."
        ) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    swap.finish()


def _holds_local_secrets(evidence: dict[str, Any]) -> bool:
    local = {_SECRETS_DIR.as_posix(), _ENCRYPTED_SECRETS.as_posix()}
    return any(
        entry.get("path") in local and entry.get("kind") != "absent"
        for entry in evidence.get("paths") or []
    )


def unopenable_secrets(
    source: Path, evidence: dict[str, Any] | None = None, project_dir: Path | None = None
) -> str | None:
    """Why this machine could not open the backup's secrets, or None.

    Restoring secrets that no local age key opens, or that the secret manager
    no longer has, would leave a lakehouse that cannot start, so restore
    checks this before it changes anything.
    """
    if evidence is not None and project_dir is not None:
        phlo_dir = project_dir / ".phlo"
        held = evidence.get("secrets_provider")
        if held:
            problem = project_secrets.check_secrets_revision(phlo_dir, held)
            return f"the backup's secrets cannot be put back: {problem}." if problem else None
        try:
            configured = project_secrets.provider_settings(phlo_dir)
        except project_secrets.ProjectSecretsError as exc:
            return str(exc)
        if configured is not None and _holds_local_secrets(evidence):
            return (
                "the backup keeps its secrets in the project, but phlo.yaml now keeps them in "
                f"{configured[0]} (secrets.provider). Run `phlo secrets use "
                f"{project_secrets.PROJECT_FILE_PROVIDER}` first, then restore."
            )
    with tarfile.open(source / ARCHIVE_NAME, "r:gz") as tar:
        try:
            member = tar.getmember(_ENCRYPTED_SECRETS.as_posix())
        except KeyError:
            return None
        handle = tar.extractfile(member)
        if handle is None:
            return None
        text = handle.read().decode("utf-8")
    try:
        document = sops_dotenv.parse(text)
        sops_dotenv.data_key(document, age_keys.load_identities())
    except (sops_dotenv.SopsFormatError, sops_dotenv.SopsDecryptError, OSError) as exc:
        return (
            f"the backup's secrets are encrypted and cannot be opened here ({exc}). "
            f"Put the project's age key in {age_keys.key_file()} or set SOPS_AGE_KEY_FILE."
        )
    return None


def reconcile(project_dir: Path, evidence: dict[str, Any]) -> list[str]:
    """Check that every recorded path is back in the project."""
    problems = []
    for entry in list(evidence.get("paths") or []):
        path = project_dir / str(entry["path"])
        if entry["kind"] == "dir" and not path.is_dir():
            problems.append(f"{entry['path']} was not restored")
        if entry["kind"] == "file" and not path.is_file():
            problems.append(f"{entry['path']} was not restored")
    return problems
