"""Project state contributions: directories a package keeps inside the project.

Services mount the whole project read-write (Dagster's code server, its
daemon, the Phlo API), so a package can keep state anywhere under it: a
DuckLake's catalogue and data files, an engine's record of what it built. A
mount of the whole project is not itself backup state, so such directories
would be left out of ``phlo backup`` unless they are named.

A package names them by registering a callable under the ``phlo.project_state``
entry point group. ``phlo services init`` calls it with the project root; it
returns project-relative directories (or files) the project keeps state in,
or nothing when the project does not use the package. They are recorded on
the services that mount the project as the ``phlo.backup.state`` Compose
label, which ``phlo backup`` reads.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath

PROJECT_STATE_ENTRY_POINT_GROUP = "phlo.project_state"
STATE_LABEL = "phlo.backup.state"

ProjectStateContributor = Callable[[Path], Iterable[str]]


def validate_state_path(path: str) -> str:
    """Return ``path`` as a clean relative POSIX path, or raise ValueError."""
    if not isinstance(path, str) or not path.strip() or "," in path:
        raise ValueError(f"project state path {path!r} must be a relative path inside the project")
    candidate = PurePosixPath(path.strip())
    if candidate.is_absolute() or ".." in candidate.parts or candidate == PurePosixPath("."):
        raise ValueError(f"project state path {path!r} must be a relative path inside the project")
    return candidate.as_posix()


__all__ = [
    "PROJECT_STATE_ENTRY_POINT_GROUP",
    "STATE_LABEL",
    "ProjectStateContributor",
    "validate_state_path",
]
