"""Run a command as a service of the stack that is a process on this machine.

``phlo services start --native`` starts services that would be containers as processes
here. A command that belongs in such a service has no container to run in, so it runs
here with what the service gets: ``python -m phlo.cli.commands.as_process SERVICE ...``.
The values are looked up in there, so no secret stands on a command line.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def runs_as_process(root: Path, service: str) -> bool:
    """Whether the project's ``service`` is a process here now."""
    from phlo.hostjobs.processes import service_processes

    return service_processes(root).get(service, False)


def command_as(service: str, child: Sequence[str]) -> list[str]:
    """How to run ``child`` with what the ``service`` gets."""
    return [sys.executable, "-m", __name__, service, *child]


def main(service: str, child: Sequence[str]) -> int:
    """Run ``child`` with the environment of the ``service``, and give its exit code."""
    from phlo.cli.commands.services.processes import native_service_values
    from phlo.config.env import resolve_project_root
    from phlo.plugins.compose.native import NativeProcessManager
    from phlo.plugins.discovery.services import ServiceDiscovery

    root = resolve_project_root(None)
    environment = NativeProcessManager(root).environment_of(
        ServiceDiscovery().discover()[service], native_service_values(root)(service)
    )
    return subprocess.call([*child], env=environment or {**os.environ}, cwd=root)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2:]))
