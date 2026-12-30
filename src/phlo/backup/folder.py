"""Back up and restore a project that runs without containers.

Its tables, databases, secrets and run history are files in ``.phlo``. With the project's
settings they are the part ``project`` of the set. A tool that runs in a container beside its processes has
its data in volumes, the part ``volumes``. The project's services are stopped and commands
that start runs are held off while the files are read or replaced, so the set
describes one instant.
"""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from phlo.backup import project_files, settings_files
from phlo.cache_folders import is_cache
from phlo.deploy import hold
from phlo.hostjobs import steps

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

    from phlo.backup.stack import ComposeStack

# How long a backup waits for the runs that someone started in a terminal.
_WAIT_SECONDS = 1800
# Kept out: what a restore must not bring back, and what only says what runs now.
_LEFT_OUT = frozenset(
    {
        "backups",
        "upgrade-backups",
        "logs",
        "native-logs",
        "native-processes.json",
        "native-stopped.json",
        "deploy",
        # That this folder is on the machine of `phlo host add`.
        "host",
        # Under which address this computer shares Observatory. Elsewhere it would lock people out.
        "sharing.json",
        # The helper keeps running, and holds a lock in here.
        "host-jobs",
    }
)


class ProjectServices(Protocol):
    """The project's running processes, as a backup stops and starts them."""

    def running_services(self) -> list[str]:
        """The services whose process is alive."""
        ...

    def containers(self) -> ComposeStack | None:
        """The stack of the tools that run in containers, or None without any."""
        ...

    def stop(self, services: Sequence[str]) -> None:
        """Stop these services and wait until they are gone."""
        ...

    def start(self, services: Sequence[str]) -> None:
        """Start these services, with what they need, and wait until they answer."""
        ...


def state_paths(project_dir: Path) -> list[Path]:
    """The project-relative paths that hold what cannot be made again."""
    return sorted({*_lake_paths(project_dir), *settings_files.paths(project_dir)})


def _lake_paths(project_dir: Path) -> list[Path]:
    from phlo.plugins.compose.project_state import project_state_paths

    phlo_dir = project_dir / ".phlo"
    inside = {
        path.relative_to(project_dir)
        for path in (phlo_dir.iterdir() if phlo_dir.is_dir() else ())
        if path.name not in _LEFT_OUT
        and path.suffix not in {".lock", ".tmp"}
        and not is_cache(path)
    }
    declared = {Path(path) for path in project_state_paths(project_dir)}
    return sorted(inside | {path for path in declared if path.parts[0] != ".phlo"})


@contextmanager
def quiet(
    project_dir: Path, services: ProjectServices, progress: Callable[[str], None]
) -> Generator[list[str], None, None]:
    """Stop what writes to the project for the block; yields the services that ran.

    They are not started again here: a restore that fails must leave them stopped.
    """
    with hold.no_new_runs(project_dir, wait_seconds=_WAIT_SECONDS, progress=progress):
        running = services.running_services()
        if running:
            steps.step("Stop the services")
            progress(f"Stopping {', '.join(running)}")
            services.stop(running)
        yield running


def restore(project_dir: Path, set_dir: Path, evidence: dict[str, Any]) -> dict[str, Any]:
    """Make ``.phlo`` and the settings hold what the backup holds, and nothing made after it.

    Returns the record with what it took away, as absent.
    """
    evidence = settings_files.with_later_files(project_dir, evidence)
    kept = {str(entry["path"]) for entry in evidence.get("paths") or []}
    since = [
        {"path": path.as_posix(), "kind": "absent"}
        for path in _lake_paths(project_dir)
        if path.as_posix() not in kept
    ]
    done = {**evidence, "paths": [*evidence["paths"], *since]}
    project_files.restore(project_dir, set_dir / "project", done)
    return done


def keep_version(project_dir: Path, evidence: Mapping[str, Any]) -> list[str]:
    """Undo what a restore did to files of the git version, and name them.

    A machine that gets its settings with each version must not end up with those of a
    backup: they can name another machine, and the next deploy would refuse the change.
    """
    paths = [str(entry["path"]) for entry in evidence.get("paths") or []]
    # Leaves alone what somebody changed in the project and no backup holds, such as a model.
    changed = _git(project_dir, "diff", "--name-only", "-z", "HEAD", "--", *paths)
    names = [name for name in changed.split("\0") if name]
    if names:
        _git(project_dir, "checkout", "--quiet", "HEAD", "--", *names)
    return names


def _git(project_dir: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", *arguments], cwd=project_dir, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"git: {done.stderr.strip()}")
    return done.stdout
