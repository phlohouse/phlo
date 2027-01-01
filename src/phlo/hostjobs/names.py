"""The names by which this computer opens Observatory and the tools of a puddle.

``http://observatory.phlo.localhost`` needs no setup: browsers take every name that ends in
``.localhost`` for the computer they run on. Several projects may run at once and only one
process can have port 80, so each project's process (:mod:`phlo.hostjobs.names_process`)
writes down here that it runs, and the one that has the port serves the names of all.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from phlo.config.project import project_model_now, runs_without_containers
from phlo.hosting.machine import on_host
from phlo.hostjobs import store, usage
from phlo.process_lock import lock_file, lock_is_free

DOMAIN = "phlo.localhost"
#: Where a browser looks first, and what an ordinary user of Linux may have instead.
PORTS = (80, 8880)
_FILE = "names.json"
_NOT_IN_A_NAME = re.compile(r"[^a-z0-9]+")


class Running(BaseModel):
    """A project whose names are served, since when."""

    root: Path
    project: str
    since: float


class _Served(BaseModel):
    port: int


@dataclass(frozen=True, slots=True)
class Target:
    """What a name leads to."""

    root: Path
    service: str
    title: str
    port: int


def are_on(root: Path) -> bool:
    """Whether this project wants names from the shared host proxy.

    Enabled by default for containerless projects, and opt-in for containerized
    lakehouses via ``ports: {shared_names: true}``. Nobody has a browser on a
    machine of ``phlo host add``.
    """
    if on_host(root):
        return False
    model = project_model_now(root)
    if not model.names:
        return False
    return runs_without_containers(root) or model.ports.shared_names


def _folder() -> Path:
    """Where the projects of this user find each other."""
    chosen = os.environ.get("XDG_STATE_HOME", "").strip()
    return (Path(chosen) if chosen else Path.home() / ".local" / "state") / "phlo" / "names"


def mark() -> str:
    """Tells the names of this user from those of another, who may have the port."""
    return hashlib.sha256(str(_folder()).encode()).hexdigest()[:16]


def _entry(root: Path) -> Path:
    return _folder() / f"{hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]}.json"


@contextlib.contextmanager
def running(root: Path, project: str, since: float) -> Generator[bool]:
    """Be on the list of projects for the block. Yields False when another process is."""
    path = _entry(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        if not lock_file(handle):
            yield False
            return
        handle.truncate(0)
        handle.write(Running(root=root.resolve(), project=project, since=since).model_dump_json())
        handle.flush()
        try:
            yield True
        finally:
            handle.truncate(0)
            (root / store.RECORDS / _FILE).unlink(missing_ok=True)


def projects() -> list[Running]:
    """The projects whose names are served now, the one that started first at the top."""
    found = []
    for path in _folder().glob("*.json"):
        # The entry of a process that has ended stays, but nothing holds its lock.
        with contextlib.suppress(OSError, ValidationError):
            if not lock_is_free(path):
                found.append(Running.model_validate_json(path.read_text("utf-8")))
    return sorted(found, key=lambda one: (one.since, str(one.root)))


def targets() -> dict[str, Target]:
    """What every name leads to.

    The project that started first has the short names. Each has names with its own in them.
    """
    found: dict[str, Target] = {}
    taken: set[str] = set()
    for place, one in enumerate(projects()):
        label = _label(one.project)
        if label in taken:
            label = f"{label}-{place + 1}"
        taken.add(label)
        seen = usage.last_seen(one.root)
        for service in seen.services if seen else ():
            page = service.page
            # A page with https needs a certificate for its name, and one that only the
            # project's ingress serves has a name there.
            if page is None or page.scheme != "http" or page.by_ingress:
                continue
            target = Target(one.root, service.service, page.title, page.port)
            if place == 0:
                found[f"{service.service}.{DOMAIN}"] = target
            found[f"{service.service}.{label}.{DOMAIN}"] = target
    return found


def _label(project: str) -> str:
    return _NOT_IN_A_NAME.sub("-", project.lower()).strip("-")[:63] or "project"


def serve_at(root: Path, port: int) -> None:
    """Note at which port the names of this project answer."""
    store.write_private(root / store.RECORDS / _FILE, json.dumps({"port": port}))


def addresses(root: Path) -> dict[str, str]:
    """The address with a name of each service of this project that has one, by service."""
    try:
        served = _Served.model_validate_json((root / store.RECORDS / _FILE).read_text("utf-8"))
        if lock_is_free(_entry(root)):
            return {}
    except (OSError, ValidationError):
        return {}
    port = "" if served.port == 80 else f":{served.port}"
    found: dict[str, str] = {}
    for name, target in targets().items():
        if target.root == root.resolve():
            # The short one comes first.
            found.setdefault(target.service, f"http://{name}{port}")
    return found
