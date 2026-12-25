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
Generated configuration (files recorded in ``.phlo/upgrade-baseline.json``),
logs, tool caches and tool state (``.cache`` and ``.local`` directories) and the
backups themselves are left out.
"""

from __future__ import annotations

import json
import os
import shutil
import tarfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from phlo.backup.capabilities import declared_state_paths
from phlo.backup.stack import ComposeStack
from phlo.cache_folders import is_cache
from phlo.changes.records import DONE as CHANGES_DONE
from phlo.config import age_keys, project_secrets, sops_dotenv
from phlo.config.layout import project_env_paths
from phlo.config.project_secrets import ENCRYPTED_SECRETS_FILE
from phlo.hostjobs.store import REQUESTS as HOST_REQUESTS

ARCHIVE_NAME = "files.tar.gz"
_BASELINE = Path(".phlo/upgrade-baseline.json")
_EXCLUDED = (Path(".phlo/logs"), Path(".phlo/backups"))
_SECRETS_DIR = Path(".phlo/secrets")
_ENCRYPTED_SECRETS = Path(".phlo") / ENCRYPTED_SECRETS_FILE
_PERSONAL_COMPOSE = (Path(".phlo/overrides/compose.yaml"), Path(".phlo/compose.local.yaml"))
# Tool caches and tool state inside a mounted directory are not project state.
# Containers that run as root leave them root-owned where the operator cannot
# remove them (0.18's uv cache in .phlo/dagster/.cache, uv's credentials store in
# .phlo/dagster/.local/share/uv), so restore leaves them where they are instead
# of failing on them.
_TOOL_DIRS = frozenset({".cache", ".local"})


def _state(project_dir: Path) -> Callable[[tarfile.TarInfo], tarfile.TarInfo | None]:
    def keep(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
        path = Path(member.name)
        # A request that waited for the host then must not run when the backup comes back.
        if HOST_REQUESTS in path.parents or _TOOL_DIRS.intersection(path.parts):
            return None
        return None if member.isdir() and is_cache(project_dir / path) else member

    return keep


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
    # Personal Compose overrides are git-ignored, so only a backup keeps them.
    paths.update(_PERSONAL_COMPOSE)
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


def linked_path(project_dir: Path, paths: Iterable[Path]) -> str | None:
    """Why the project cannot be backed up when one of ``paths`` is a symbolic link."""
    linked = [path.as_posix() for path in paths if (project_dir / path).is_symlink()]
    if not linked:
        return None
    return (
        f"{', '.join(linked)} is a symbolic link, and a backup holds only what is inside the "
        "project. Put the folder itself in the project, or mount its real path in the service."
    )


def backup(project_dir: Path, paths: Iterable[Path], destination: Path) -> dict[str, Any]:
    """Archive the project's secrets and runtime state; return the evidence."""
    paths = list(paths)
    if problem := linked_path(project_dir, paths):
        raise RuntimeError(problem)
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / ARCHIVE_NAME
    recorded: list[dict[str, Any]] = []
    with tarfile.open(archive, "w:gz") as tar:
        for relative in paths:
            absolute = project_dir / relative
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


def _clear(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        for child in path.iterdir():
            if not (child.is_dir() and not child.is_symlink()):
                child.unlink()
            elif child.name in _TOOL_DIRS:
                continue
            elif _contains_cache(child):
                _clear(child)
                if not any(child.iterdir()):
                    child.rmdir()
            else:
                shutil.rmtree(child)


def _contains_cache(path: Path) -> bool:
    return any(found.is_dir() for name in _TOOL_DIRS for found in path.rglob(name))


def outside_path(project_dir: Path, evidence: dict[str, Any]) -> str | None:
    """Why a restore cannot start when a path of the backup now leads out of the project."""
    project_dir = project_dir.resolve()
    outside = [
        str(entry["path"])
        for entry in evidence.get("paths") or []
        if project_dir not in (project_dir / str(entry["path"])).resolve().parents
    ]
    if not outside:
        return None
    return (
        f"{', '.join(outside)} leads out of the project, through a symbolic link for example, "
        "and a restore changes only what is inside it. Put a folder there first."
    )


def restore(project_dir: Path, source: Path, evidence: dict[str, Any]) -> None:
    """Make each recorded path hold exactly what the backup holds."""
    project_dir = project_dir.resolve()
    entries = list(evidence.get("paths") or [])
    if problem := outside_path(project_dir, evidence):
        raise RuntimeError(problem)
    for entry in entries:
        target = (project_dir / str(entry["path"])).resolve()
        _clear(target)
        if entry["kind"] != "dir" and target.is_dir() and not target.is_symlink():
            # A file, or a path absent at backup time, must not stay a directory.
            target.rmdir()
    if not any(str(entry["path"]) == _ENCRYPTED_SECRETS.as_posix() for entry in entries):
        # A backup from before encryption keeps its secrets in .phlo/secrets/;
        # an encrypted file left beside them would hold the wrong credentials.
        (project_dir / _ENCRYPTED_SECRETS).unlink(missing_ok=True)
    with tarfile.open(source / ARCHIVE_NAME, "r:gz") as tar:
        tar.extractall(project_dir, filter="data")
    held = evidence.get("secrets_provider")
    if held:
        project_secrets.restore_secrets_revision(project_dir / ".phlo", held)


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
