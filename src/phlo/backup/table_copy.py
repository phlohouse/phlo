"""Open a backup beside the running project, so that something can be read from it.

A restore of the whole lakehouse replaces what is there. Reading one table from a
backup must change nothing, so the backup is put back in a folder of its own,
``.phlo/backups/.table-restore/``. For a stack of containers that folder has a Compose
project of its own too: only the services that hold tables or the list of them, with new
volumes, a network that the running stack is not on, and no published ports. The
project's code and generated files, which no backup holds, are shown to it from the
project itself, read-only.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tarfile
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from phlo.backup import postgres, project_files, settings_files, volumes
from phlo.backup.capabilities import holds_tables
from phlo.backup.errors import BackupError
from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack, StackError, StackModel
from phlo.backup.stack import project_name as stack_project_name
from phlo.cache_folders import is_cache
from phlo.config.layout import env_defaults_path
from phlo.config.project_secrets import project_env_values, render_dotenv
from phlo.hostjobs import steps
from phlo.infrastructure.container_backend import required_variables
from phlo.logging import get_logger

logger = get_logger(__name__)

FOLDER = Path(".phlo/backups/.table-restore")
# Where the copy writes the tables that were asked for, inside its own folder.
EXPORTS = Path(".phlo/table-restore")
SUFFIX = "-table-restore"
_PHLO = Path(".phlo")
# Of .phlo, the copy sees only what cannot be in the backup and is no state either.
_SHARED = frozenset({_PHLO / "certs"})
_CACHE_DEPTH = 3
# In a container's home folder: tools fill the first again, and make the second themselves.
_TOOL_CACHE, _TOOL_STATE = ".cache", ".local"
# Each container that installs the project writes this beside its code.
_BUILT = "*.egg-info"
READ_SECONDS = 24 * 3600
_LABELS = ("com.docker.compose.project", "io.podman.compose.project")
_MARGIN = 1024**3


@dataclass(frozen=True, slots=True)
class Shown:
    """Something of the project that the copy sees where the backup has nothing."""

    path: Path
    writable: bool = False


def _made_by_tools(path: Path) -> bool:
    return path.name == _TOOL_STATE or path.match(_BUILT)


class ProjectCopy:
    """The files of a backup in a folder of their own, and what the project lends to it."""

    def __init__(self, project_dir: Path, evidence: Mapping[str, Any]) -> None:
        """Describe the copy of a backup whose project part is ``evidence``."""
        self.project_dir = project_dir
        self.root = project_dir / FOLDER
        self._held = {Path(str(entry["path"])) for entry in evidence.get("paths") or []}

    def unpack(self, source: Path, evidence: dict[str, Any]) -> None:
        """Put the backup's files in the folder."""
        self.root.mkdir(parents=True, mode=0o700)
        project_files.check_restorable(self.root, source, evidence)
        with tarfile.open(source / project_files.ARCHIVE_NAME, "r:gz") as tar:
            tar.extractall(self.root, filter="data")
        if not settings_files.held_by(evidence):
            # A backup from before settings were in it: the ones of now say where tables are.
            for path in settings_files.paths(self.project_dir):
                self._lend_a_copy(path)
        # It says which of the two places for environment files this project uses.
        self._lend_a_copy(_PHLO / ".gitignore")

    def _lend_a_copy(self, path: Path) -> None:
        there, here = self.project_dir / path, self.root / path
        if not there.exists() or here.exists():
            return
        here.parent.mkdir(parents=True, exist_ok=True)
        if there.is_dir():
            shutil.copytree(there, here, symlinks=True)
        else:
            shutil.copyfile(there, here)
        self._held.add(path)

    def holds(self, path: Path) -> bool:
        """Whether the backup says what is, or is not, at this place in the project."""
        return path in self._held or any(parent in self._held for parent in path.parents)

    def _holds_inside(self, path: Path) -> bool:
        return any(path in held.parents for held in self._held)

    def shown(self, folder: Path = Path()) -> Iterator[Shown]:
        """What the project lends inside ``folder``, where the backup has nothing to say."""
        for child in sorted((self.project_dir / folder).iterdir()):
            path = folder / child.name
            if path == _PHLO:
                yield from self._shown_of_phlo()
            elif self.holds(path) or not child.exists() or _made_by_tools(child):
                continue
            elif child.is_dir() and (child.name == _TOOL_CACHE or is_cache(child)):
                yield Shown(path, writable=True)
            elif child.is_dir() and (self._holds_inside(path) or any(child.glob(_BUILT))):
                # Its entries one by one: then the copy can write beside them.
                yield from self.shown(path)
            else:
                yield Shown(path)

    def _shown_of_phlo(self) -> Iterator[Shown]:
        for path in sorted(_SHARED):
            if (self.project_dir / path).is_dir() and not self.holds(path):
                yield Shown(path)
        top = self.project_dir / _PHLO
        for found, folders, _files in os.walk(top):
            inside = Path(found).relative_to(top)
            caches = [name for name in folders if is_cache(Path(found) / name)]
            yield from (Shown(_PHLO / inside / name, writable=True) for name in sorted(caches))
            deep = len(inside.parts) + 1 >= _CACHE_DEPTH
            folders[:] = [
                name
                for name in folders
                if not deep and name not in caches and Path(found) / name != self.root.parent
            ]

    def make_place(self, shown: Shown) -> None:
        """Make the empty file or folder that a mount of ``shown`` covers."""
        place = self.root / shown.path
        if (self.project_dir / shown.path).is_dir():
            place.mkdir(parents=True, exist_ok=True)
        else:
            place.parent.mkdir(parents=True, exist_ok=True)
            place.touch()

    def link_shown(self) -> None:
        """Lead to what the project lends, for processes that read the folder directly."""
        for shown in self.shown():
            place = self.root / shown.path
            place.parent.mkdir(parents=True, exist_ok=True)
            if place.is_symlink() or place.exists():
                continue
            place.symlink_to(self.project_dir / shown.path)

    def file(self, source: str) -> str:
        """Where the copy finds one file that a Compose file names."""
        path = self._inside(source)
        return str(self.root / path) if path is not None and self.holds(path) else source

    def _inside(self, source: str) -> Path | None:
        try:
            return Path(os.path.normpath(source)).relative_to(self.project_dir)
        except ValueError:
            return None

    def mounts(self, mount: Mapping[str, Any]) -> list[dict[str, Any]]:
        """What a bind mount of the project becomes: nothing it writes reaches the project."""
        path = self._inside(str(mount.get("source") or ""))
        if path is None:
            return [dict(mount)]
        live, here = self.project_dir / path, self.root / path
        own = {**mount, "source": str(here)}
        if self.holds(path):
            if not here.exists() and not live.is_file():
                here.mkdir(parents=True)
            return [own] if here.exists() else []
        if not live.is_dir() or (mount.get("read_only") and not self._holds_inside(path)):
            return [{**mount, "read_only": True}]
        here.mkdir(parents=True, exist_ok=True)
        found = [own]
        for shown in self.shown(path):
            self.make_place(shown)
            target = PurePosixPath(str(mount["target"]), *shown.path.relative_to(path).parts)
            found.append(
                {
                    "type": "bind",
                    "source": str(self.project_dir / shown.path),
                    "target": str(target),
                    "read_only": not shown.writable,
                }
            )
        return found


def needed_services(
    raw: Mapping[str, Any], running: Collection[str], known: Collection[str] = ()
) -> list[str]:
    """The services that hold tables or the list of them, with what those need.

    ``known`` are more that do, for Compose files made before services said so. One of a
    profile that is not in use does not count.
    """
    services: Mapping[str, Any] = raw.get("services") or {}
    wanted = [
        name
        for name, spec in services.items()
        if name == POSTGRES_SERVICE
        or (
            (name in known or holds_tables(_labels(spec)))
            and (name in running or not spec.get("profiles"))
        )
    ]
    return with_needs(services, wanted)


def with_needs(services: Mapping[str, Any], wanted: Collection[str]) -> list[str]:
    """These services of a Compose file, and the ones that they depend on."""
    left = list(wanted)
    found: list[str] = []
    while left:
        name = left.pop()
        if name not in found and name in services:
            found.append(name)
            left.extend(services[name].get("depends_on") or {})
    return sorted(found)


def _labels(spec: Mapping[str, Any]) -> dict[str, str]:
    labels = spec.get("labels") or {}
    if isinstance(labels, list):
        return dict(item.split("=", 1) for item in labels if "=" in item)
    return labels


_LEFT_OUT = (
    "build",
    "container_name",
    "develop",
    "labels",
    "network_mode",
    "networks",
    "ports",
    "profiles",
    "pull_policy",
    "restart",
)


def copy_config(
    raw: Mapping[str, Any],
    resolved: Mapping[str, Any],
    *,
    name: str,
    keep: Collection[str],
    reader: str,
    images: Mapping[str, str],
    project: ProjectCopy,
) -> dict[str, Any]:
    """The Compose file of the copy, made from the project's own.

    ``raw`` still has its ``${NAME}`` references, so no secret is written down. ``keep``
    are the services that start, and ``reader`` the one whose image runs phlo. Volumes
    and networks lose the names and options that would lead to the ones in use.
    """
    services: dict[str, Any] = {}
    used: dict[str, set[str]] = {"volumes": set(), "configs": set(), "secrets": set()}
    for service in sorted({*keep, reader}):
        spec = copy.deepcopy(dict(raw["services"][service]))
        _leave_out(spec)
        spec["image"] = images[service]
        needs = {} if service == reader else _mapping(spec.get("depends_on"))
        needs = {other: how for other, how in needs.items() if other in keep}
        spec.pop("depends_on", None)
        if needs:
            spec["depends_on"] = {
                other: how or {"condition": "service_started"} for other, how in needs.items()
            }
        mounts: list[dict[str, Any]] = []
        for mount in resolved["services"][service].get("volumes") or ():
            if mount.get("type") == "bind":
                mounts += project.mounts(mount)
                continue
            if mount.get("type") == "volume" and mount.get("source"):
                used["volumes"].add(str(mount["source"]))
            mounts.append(dict(mount))
        spec["volumes"] = mounts
        if spec.get("env_file"):
            spec["env_file"] = [
                {**entry, "path": project.file(str(entry["path"])), "required": False}
                for entry in map(_env_file, _listed(spec["env_file"]))
            ]
        for kind in ("configs", "secrets"):
            used[kind].update(
                str(item["source"] if isinstance(item, Mapping) else item)
                for item in spec.get(kind) or ()
            )
        services[service] = spec
    config: dict[str, Any] = {
        "name": name,
        "services": services,
        "volumes": {key: {} for key in sorted(used["volumes"])},
        "networks": {"default": {}},
    }
    for kind in ("configs", "secrets"):
        config[kind] = {
            key: _own_source(value, project)
            for key, value in (raw.get(kind) or {}).items()
            if key in used[kind]
        }
    return config


def _leave_out(spec: dict[str, Any]) -> None:
    """Take from a service what would tie it to the running stack."""
    aliases = [
        alias
        for network in _mapping(spec.get("networks")).values()
        for alias in (network or {}).get("aliases") or ()
    ]
    for key in _LEFT_OUT:
        spec.pop(key, None)
    if aliases:
        spec["networks"] = {"default": {"aliases": sorted(set(aliases))}}


def tools_config(
    raw: Mapping[str, Any],
    *,
    name: str,
    keep: Collection[str],
    publish: Callable[[str, Any], str],
    project: ProjectCopy,
) -> dict[str, Any]:
    """The Compose file of a copy's tools, made from ``raw``, the merged files of the backup.

    Processes reach these at a port of this computer, which ``publish`` chooses.
    """
    services: dict[str, Any] = {}
    for service in sorted(keep):
        spec = copy.deepcopy(dict(raw["services"][service]))
        ports = [publish(service, port) for port in spec.get("ports") or ()]
        _leave_out(spec)
        spec.setdefault("image", f"{stack_project_name(project.project_dir)}-{service}")
        spec["ports"] = ports
        spec["volumes"] = [
            own for mount in spec.get("volumes") or () for own in _own_mounts(mount, project)
        ]
        services[service] = spec
    return {
        "name": name,
        "services": services,
        "volumes": {key: {} for key in raw.get("volumes") or {}},
        "networks": {"default": {}},
        **{
            kind: {key: _own_source(value, project) for key, value in (raw.get(kind) or {}).items()}
            for kind in ("configs", "secrets")
        },
    }


def _own_mounts(mount: Mapping[str, Any], project: ProjectCopy) -> list[dict[str, Any]]:
    """The files' own paths lead to the copy already; a full path can lead to the project."""
    if mount.get("type") != "bind" or Path(str(mount["source"])).is_relative_to(project.root):
        return [dict(mount)]
    return project.mounts(mount)


def _quiet(_message: str) -> None:
    return None


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else dict.fromkeys(value or ())


def _listed(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else [value]


def _env_file(entry: Any) -> dict[str, Any]:
    return dict(entry) if isinstance(entry, Mapping) else {"path": str(entry)}


def _own_source(value: Mapping[str, Any], project: ProjectCopy) -> dict[str, Any]:
    found = {key: item for key, item in value.items() if key not in ("name", "external")}
    if value.get("external"):
        return dict(value)
    if found.get("file"):
        found["file"] = project.file(str(found["file"]))
    return found


def require_engine_space(stack: ComposeStack, needed: int) -> None:
    """Refuse when the engine's disk cannot hold the copy: a full one stops everything."""
    said = stack.run(
        [
            *stack.helper_run_args(),
            "--entrypoint",
            "df",
            volumes.helper_image(stack),
            "-Pk",
            "/",
        ]
    ).decode()
    free = int(said.splitlines()[-1].split()[3]) * 1024
    if free < needed + _MARGIN:
        gigabyte = 1024**3
        raise BackupError(
            f"opening the backup beside the project takes about {needed / gigabyte:.1f} GB "
            f"for a while, with 1 GB to spare, and the container engine's disk has "
            f"{free / gigabyte:.1f} GB free. Nothing was changed."
        )


def take_down(stack: ComposeStack) -> None:
    """Remove the containers, volumes and network of a copy's stack."""
    try:
        stack.run(
            stack.compose_cmd(
                "down", "--volumes", "--remove-orphans", "--timeout", "5", all_profiles=True
            )
        )
    except (StackError, RuntimeError, OSError) as exc:
        logger.warning("table_copy_down_failed", error=str(exc))


def remove_from_engine(stack: ComposeStack, name: str) -> None:
    """Remove what the engine still has of the copy called ``name``, asking through ``stack``."""
    for label in _LABELS:
        mine = f"label={label}={name}"
        for listed, remove in (
            (["ps", "-aq"], ["rm", "--force", "--volumes"]),
            (["volume", "ls", "-q"], ["volume", "rm", "--force"]),
            (["network", "ls", "-q"], ["network", "rm"]),
        ):
            found = stack.run([stack.engine, *listed, "--filter", mine]).decode().split()
            if found:
                stack.run([stack.engine, *remove, *found])


def refuse_shared_volumes(name: str, model: StackModel, live: StackModel | None = None) -> None:
    """Refuse a copy called ``name`` that would use a volume which is not its own."""
    shared = {volume for volume in model.volumes.values() if not volume.startswith(name + "_")}
    if live is not None:
        shared |= {*live.volumes.values()} & {*model.volumes.values()}
    if shared:
        raise BackupError(
            f"the copy would use the volume {', '.join(sorted(shared))}, which is not its own"
        )


class StackCopy:
    """A backup of a container stack, open beside the project."""

    def __init__(self, live: ComposeStack, reader: str, known: Collection[str] = ()) -> None:
        """Plan the copy; ``reader`` is the service whose container phlo commands run in."""
        self.live = live
        self.name = live.project_name + SUFFIX
        self.root = live.project_dir / FOLDER
        self.reader = reader
        self._known = known
        self._stack: ComposeStack | None = None

    def _open_stack(self) -> ComposeStack:
        return ComposeStack(self.root, backend=self.live.backend, name=self.name)

    def open(self, set_dir: Path, parts: dict[str, Any], progress: volumes.Progress) -> None:
        """Put the backup's databases and volumes in new ones, and start what holds tables."""
        raw = self.live.config(interpolate=False)
        resolved = self.live.config()
        running = self.live.running_services()
        keep = needed_services(raw, running, self._known)
        if self.reader not in raw["services"]:
            raise BackupError(f"the project's Compose files define no {self.reader} service")
        keep, held = self._with_data(keep, parts["volumes"], progress)
        self._check_space(set_dir, parts, held)

        project = ProjectCopy(self.live.project_dir, parts["project"])
        project.unpack(set_dir / "project", parts["project"])
        for path in project_files.PERSONAL_COMPOSE:
            # What they changed is in the project's merged files already.
            (self.root / path).unlink(missing_ok=True)
        config = copy_config(
            raw,
            resolved,
            name=self.name,
            keep=keep,
            reader=self.reader,
            images=self._images([*keep, self.reader]),
            project=project,
        )
        text = json.dumps(config, indent=1)
        self._lend_required(text)
        compose = self.root / _PHLO / "docker-compose.yml"
        compose.write_text(text, encoding="utf-8")
        compose.chmod(0o600)

        stack = self._stack = self._open_stack()
        refuse_shared_volumes(self.name, stack.model(), self.live.model())
        steps.step("Open the backup beside the project")
        progress("Opening the backup beside the project, with databases and volumes of its own")
        stack.up([POSTGRES_SERVICE])
        # What these say would read as if it happened to the project.
        restored = postgres.restore(stack, set_dir / "postgres", parts["postgres"], _quiet)
        if parts["project"].get("secrets_provider"):
            # The secret manager gives the password of now, the dump had the one of then.
            postgres.use_configured_password(stack)
        copied = volumes.restore(stack, set_dir / "volumes", held, _quiet)
        problems = [
            *postgres.reconcile(parts["postgres"], restored),
            *volumes.reconcile(held, copied),
        ]
        if problems:
            raise BackupError("the backup did not open as it was made:\n  " + "\n  ".join(problems))
        # A service that does one thing and ends starts with what waits for it. Compose takes
        # its end for a failure when it is asked to start it by name.
        ends = {
            other
            for spec in config["services"].values()
            for other, how in (spec.get("depends_on") or {}).items()
            if how["condition"] == "service_completed_successfully"
        }
        rest = [name for name in keep if name not in {POSTGRES_SERVICE, *ends}]
        if rest:
            progress(f"Starting {', '.join(rest)} beside the project")
            stack.up(rest)

    def _images(self, services: Sequence[str]) -> dict[str, str]:
        """The image each service has: one that Compose builds is called after the project."""
        model = self.live.model().services
        return {name: model[name].image or f"{self.live.project_name}-{name}" for name in services}

    def _with_data(
        self, wanted: Sequence[str], evidence: Mapping[str, Any], progress: volumes.Progress
    ) -> tuple[list[str], dict[str, Any]]:
        """Those of the services whose volumes the backup has, and that part of its volumes.

        One that the project got after the backup has no tables in it to serve.
        """
        model = self.live.model()
        copied = volumes.volumes_to_copy(self.live)
        records = dict(evidence.get("volumes") or {})
        keep: list[str] = []
        held: set[str] = set()
        newer: list[str] = []
        for name in wanted:
            needs = {
                mount.source
                for mount in model.services[name].mounts
                if mount.type == "volume" and mount.source in copied
            }
            if needs <= set(records):
                keep.append(name)
                held |= needs
            else:
                newer.append(name)
        if newer:
            progress(f"Leaving out {', '.join(newer)}: the backup is from before it was there")
        return keep, {**evidence, "volumes": {key: records[key] for key in sorted(held)}}

    def _lend_required(self, compose: str) -> None:
        """Values the Compose files of now require, which did not exist at the backup."""
        then = project_env_values(self.root / _PHLO)
        now = project_env_values(self.live.phlo_dir)
        lent = {
            name: now[name]
            for name in sorted(required_variables(compose))
            if name not in then and name in now
        }
        target = env_defaults_path(self.root / _PHLO)
        target.parent.mkdir(parents=True, exist_ok=True)
        before = target.read_text(encoding="utf-8") if target.is_file() else ""
        if before and not before.endswith("\n"):
            before += "\n"
        target.write_text(before + render_dotenv(lent), encoding="utf-8")
        target.chmod(0o600)

    def _check_space(
        self, set_dir: Path, parts: Mapping[str, Any], held: Mapping[str, Any]
    ) -> None:
        archives = [
            set_dir / "volumes" / str(record["file"])
            for record in held["volumes"].values()
            if record.get("present")
        ]
        dumps = [
            set_dir / "postgres" / str(record["file"])
            for record in parts["postgres"]["databases"].values()
        ]
        # The tables' files are compressed already, and a dump about five times.
        needed = sum(path.stat().st_size for path in archives) + 5 * sum(
            path.stat().st_size for path in dumps
        )
        require_engine_space(self.live, needed)

    def run(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Run a phlo command in a new container of the reader, against the copy."""
        assert self._stack is not None
        argv = self._stack.compose_cmd(
            "run", "--rm", "--no-deps", "-T", self.reader, *command, all_profiles=True
        )
        return subprocess.run(
            argv,
            cwd=self.root,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=READ_SECONDS,
            check=False,
        )

    def close(self) -> None:
        """Remove the copy's containers, volumes, network and files."""
        if (self.root / _PHLO / "docker-compose.yml").is_file():
            take_down(self._stack or self._open_stack())
        self._stack = None
        remove_from_engine(self.live, self.name)
        self._remove_files()

    def _remove_files(self) -> None:
        if not self.root.exists():
            return
        try:
            shutil.rmtree(self.root)
        except OSError:
            # A container that runs as another user left files that only the engine can remove.
            self.live.helper(
                str(self.root),
                "find /volume -mindepth 1 -delete",
                image=volumes.helper_image(self.live),
                read_only=False,
            )
            shutil.rmtree(self.root)
