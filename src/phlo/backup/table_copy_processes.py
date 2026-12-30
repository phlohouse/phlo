"""Open a backup of a project without containers beside it, to read tables from it.

Such a project's tables are files, so most copies are only a folder. When a database or
an object store holds them, a process of its own runs on the copy's files, and answers on
a port that nothing else uses. One that only runs in a container gets a container and
volumes of its own, filled from the backup.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from phlo.backup import volumes
from phlo.backup.capabilities import holds_tables
from phlo.backup.errors import BackupError
from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack, project_name
from phlo.backup.table_copy import (
    FOLDER,
    READ_SECONDS,
    SUFFIX,
    ProjectCopy,
    refuse_shared_volumes,
    remove_from_engine,
    require_engine_space,
    take_down,
    tools_config,
    with_needs,
)
from phlo.hostjobs import steps
from phlo.infrastructure.container_backend import environment_of_the_shell, project_compose_paths
from phlo.plugins.compose import beside_processes
from phlo.plugins.discovery._service_definition import ServicePort
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence
    from pathlib import Path

    from phlo.backup.volumes import Progress

_PORT = re.compile(r"\$\{([A-Z0-9_]*PORT)\b")
_START_SECONDS = 600


def services_with_tables() -> list[ServiceDefinition]:
    """The installed services that hold tables or the list of them, PostgreSQL included."""
    return [
        service
        for name, service in sorted(ServiceDiscovery().discover().items())
        if name == POSTGRES_SERVICE or holds_tables(_labels(service))
    ]


def _labels(service: ServiceDefinition) -> dict[str, str]:
    labels = service.compose.get("labels")
    return labels if isinstance(labels, dict) else {}


class FolderCopy:
    """A backup of a project without containers, open beside the project."""

    def __init__(self, project_dir: Path, enabled: Callable[[Path], Collection[str]]) -> None:
        """Plan the copy; ``enabled`` names the services of a project that are processes."""
        self.project_dir = project_dir
        self.root = project_dir / FOLDER
        self._enabled = enabled
        self._found = found = services_with_tables()
        self._services: list[str] = []
        # Also of those that do not start: then the copy finds nothing there, and never the
        # tables of now.
        ports = {
            name
            for service in found
            for name in _PORT.findall(json.dumps([service.dev, service.compose]))
        }
        self._settings = {
            **dict(zip(sorted(ports), _free_ports(len(ports)), strict=True)),
            "PHLO_PROJECT_PATH": str(self.root),
            # The project lends its code, and nothing is written beside that.
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self._environment = {**environment_of_the_shell(), **self._settings}

    def open(self, set_dir: Path, parts: dict[str, Any], progress: Progress) -> None:
        """Unpack the backup's files and start what serves tables from them."""
        steps.step("Open the backup beside the project")
        progress("Opening the backup beside the project")
        project = ProjectCopy(self.project_dir, parts["project"])
        project.unpack(set_dir / "project", parts["project"])
        project.link_shown()
        # By the backup's own settings: what was added later has nothing in it.
        enabled = self._enabled(self.root)
        self._services = [one.name for one in self._found if one.name in enabled]
        if self._services:
            if os.geteuid() == 0:
                # PostgreSQL then runs as a user who may not open the folder of the backups.
                self._doors(0o711)
            progress(f"Starting {', '.join(self._services)} beside the project")
            done = self._phlo("services", "start", *self._services, timeout=_START_SECONDS)
            if done.returncode != 0:
                raise BackupError(
                    f"{', '.join(self._services)} did not start on the backup's files:\n"
                    + (done.stderr or done.stdout).strip()[-2000:]
                )
        self._open_tools(project, set_dir / "volumes", parts.get("volumes") or {}, progress)

    def _tools(self) -> list[str]:
        """The copy's services with tables that only run in a container."""
        known = {one.name for one in self._found}
        return [name for name in beside_processes.names(self.root) if name in known]

    def _stack(self) -> ComposeStack:
        # The ports are the copy's own, so they come before those in its files.
        return ComposeStack(
            self.root,
            beside_processes=True,
            name=project_name(self.project_dir) + SUFFIX,
            settings=self._settings,
        )

    def _publish(self, service: str, port: Any) -> str:
        """The same port of a container, at one of this computer that nothing uses."""
        known = ServicePort.parse(port)
        # The project can publish it at a fixed port. Its readers ask by the service's own name.
        names = [known.env_var] + [
            declared.env_var
            for one in self._found
            if one.name == service
            for declared in map(ServicePort.parse, one.compose.get("ports") or ())
            if declared.container_port == known.container_port
        ]
        ours = [self._settings[name] for name in names if name in self._settings]
        here = ours[0] if ours else _free_ports(1)[0]
        return f"127.0.0.1:{here}:{known.container_port}/{known.protocol}"

    def _write_tools(self, project: ProjectCopy, tools: Sequence[str]) -> None:
        """Give the tools, and what they need, a Compose file that shares nothing with others."""
        stack = self._stack()
        raw = stack.config(interpolate=False)
        config = tools_config(
            raw,
            name=stack.project_name,
            keep=with_needs(raw["services"], tools),
            publish=self._publish,
            project=project,
        )
        for layer in project_compose_paths(stack.phlo_dir):
            layer.unlink(missing_ok=True)
        merged = stack.phlo_dir / "docker-compose.yml"
        merged.write_text(json.dumps(config, indent=1), encoding="utf-8")
        merged.chmod(0o600)

    def _open_tools(
        self, project: ProjectCopy, source: Path, evidence: dict[str, Any], progress: Progress
    ) -> None:
        """Fill new volumes from the backup, and start what serves tables from them."""
        if not (tools := self._tools()):
            return
        self._write_tools(project, tools)
        stack = self._stack()
        model = stack.model()
        refuse_shared_volumes(stack.project_name, model)
        needs = {mount.source for name in tools for mount in model.services[name].mounts}
        records = {
            key: record for key, record in (evidence.get("volumes") or {}).items() if key in needs
        }
        held = {**evidence, "volumes": records}
        files = [source / str(one["file"]) for one in records.values() if one.get("present")]
        require_engine_space(stack, sum(path.stat().st_size for path in files))
        progress(f"Starting {', '.join(tools)} beside the project")
        if problems := volumes.reconcile(held, volumes.restore(stack, source, held, _quiet)):
            raise BackupError("the backup did not open as it was made:\n  " + "\n  ".join(problems))
        stack.up(tools)

    def _doors(self, mode: int) -> None:
        """Set who may pass through the folders above the copy's files; 711 lists nothing."""
        for folder in (self.root, self.root.parent):
            folder.chmod(mode)

    def _phlo(self, *command: str, timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "phlo", *command],
            cwd=self.root,
            env=self._environment,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )

    def run(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Run a phlo command against the copy."""
        return self._phlo(*command[1:], timeout=READ_SECONDS)

    def close(self) -> None:
        """Stop the copy's processes and remove its files."""
        if not self.root.exists():
            return
        if self._services:
            with suppress(subprocess.TimeoutExpired):
                self._phlo("services", "stop", *self._services, timeout=_START_SECONDS)
            self._doors(0o700)
        if self._tools():
            stack = self._stack()
            take_down(stack)
            remove_from_engine(stack, stack.project_name)
        shutil.rmtree(self.root)


def _quiet(_message: str) -> None:
    # What a restore says would read as if it happened to the project.
    return None


def _free_ports(count: int) -> list[str]:
    """That many ports which nothing listens on now."""
    open_now = [socket.socket() for _ in range(count)]
    try:
        for one in open_now:
            one.bind(("127.0.0.1", 0))
        return [str(one.getsockname()[1]) for one in open_now]
    finally:
        for one in open_now:
            one.close()
