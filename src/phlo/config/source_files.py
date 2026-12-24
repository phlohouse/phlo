"""The files that describe a project, to notice when one changed.

A process that has imported the project (a worker, a code server) works with
the files as they were. Comparing :func:`project_files` tells it to load them
again.
"""

from __future__ import annotations

from pathlib import Path

from phlo.config.layout import project_env_paths
from phlo.config.project_secrets import encrypted_secrets_path

# What Python, dbt and phlo's own dbt set-up write while assets run. Each run reads the
# profile anew, and the host and the container write their own address of the query engine to it.
_WRITTEN_WHILE_RUNNING = frozenset(
    {"target", "logs", "dbt_packages", "__pycache__", "profiles.yml", ".user.yml"}
)


def project_files(root: Path) -> dict[str, tuple[int, int]]:
    """What a change means the project must be imported again, with size and time."""
    found: dict[str, tuple[int, int]] = {}
    state = root / ".phlo"
    candidates = [root / "phlo.yaml", root / "phlo.toml"]
    candidates += [*project_env_paths(state), encrypted_secrets_path(state)]
    for folder in ("workflows", "transforms", "contracts"):
        candidates += [
            path
            for path in (root / folder).rglob("*")
            if not _WRITTEN_WHILE_RUNNING.intersection(path.relative_to(root).parts)
        ]
    for path in candidates:
        try:
            info = path.stat()
        except OSError:
            continue
        if path.is_file():
            found[str(path)] = (info.st_mtime_ns, info.st_size)
    return found
