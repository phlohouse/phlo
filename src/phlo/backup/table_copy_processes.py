"""Open a backup of a project without containers beside it, to read tables from it.

Such a project's tables are files, so most copies are only a folder. When a database or
an object store holds them, a process of its own runs on the copy's files, and answers on
a port that nothing else uses.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from phlo.backup.capabilities import holds_tables
from phlo.backup.errors import BackupError
from phlo.backup.stack import POSTGRES_SERVICE
from phlo.backup.table_copy import FOLDER, READ_SECONDS, ProjectCopy
from phlo.backup.volumes import Progress
from phlo.infrastructure.container_backend import environment_of_the_shell
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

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
        self._environment = {
            **environment_of_the_shell(),
            **dict(zip(sorted(ports), _free_ports(len(ports)), strict=True)),
            "PHLO_PROJECT_PATH": str(self.root),
        }

    def open(self, set_dir: Path, parts: dict[str, Any], progress: Progress) -> None:
        """Unpack the backup's files and start what serves tables from them."""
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
        shutil.rmtree(self.root)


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
