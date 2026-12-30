"""The files that describe a project, to notice when one changed.

A process that has imported the project (a worker, a code server) works with
the files as they were. Comparing :func:`project_files` tells it to load them
again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.layout import project_env_paths
from phlo.config.project_file import project_file_names
from phlo.config.project_secrets import encrypted_secrets_path
from phlo.config.workspace_files import workspace_file_names
from phlo.descriptions import project_descriptions

if TYPE_CHECKING:
    from pathlib import Path

# What Python, dbt and phlo's own dbt set-up write while assets run. Each run reads the
# profile anew, and the host and the container write their own address of the query engine to it.
_WRITTEN_WHILE_RUNNING = frozenset(
    {"target", "logs", "dbt_packages", "__pycache__", "profiles.yml", ".user.yml", ".lock"}
)
_OTHERS_WITH_CODE = ("transforms", "dbt", "contracts", "stencils")


def project_files(root: Path, pipelines: Path | None = None) -> dict[str, tuple[int, int]]:
    """What a change means the project must be imported again, with size and time.

    ``pipelines`` is the folder that holds them, where the project names another one.
    Of what is said about tables, only which are turned off counts: that changes schedules.
    """
    found: dict[str, tuple[int, int]] = {}
    state = root / ".phlo"
    names = [*project_file_names(root), *workspace_file_names(root)]
    candidates = [root / name for name in names]
    candidates += [*project_env_paths(state), encrypted_secrets_path(state)]
    code = (pipelines or root / "domains", *(root / name for name in _OTHERS_WITH_CODE))
    for folder in code:
        candidates += [
            path
            for path in folder.rglob("*")
            if not _WRITTEN_WHILE_RUNNING.intersection(path.relative_to(folder).parts)
        ]
    for path in candidates:
        try:
            info = path.stat()
        except OSError:
            continue
        if path.is_file():
            found[str(path)] = (info.st_mtime_ns, info.st_size)
    for name, said in project_descriptions(root).items():
        if said.turned_off:
            found[f"turned off: {name}"] = (0, 0)
    return found
