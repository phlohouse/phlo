"""Writable bind directories a service needs before its container starts.

Docker creates a missing bind source as root, which the non-root service then
cannot write, and a bind declared with ``create_host_path: false`` fails
outright. ``phlo services init``/``start`` and the one-off containers ``phlo
upgrade`` runs create them first.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def prepare_runtime_directories(phlo_dir: Path, service_names: Iterable[str]) -> None:
    """Create default API writable binds before Docker can create them as root.

    Existing files, permissions and ownership are deliberately not changed.
    The generated Linux API runs as the operator's UID/GID, and so does the
    opt-in Trino query audit sink, which writes ``.phlo/audit/trino``.
    """
    names = set(service_names)
    root = phlo_dir.parent
    if "trino-audit" in names:
        for relative in (".phlo/audit", ".phlo/audit/trino"):
            _make_private_directory(root, relative, 0o700)
    if "phlo-api" not in names:
        return
    for relative, mode in (
        (".phlo/logs", 0o700),
        (".phlo/audit", 0o700),
        (".phlo/state", 0o700),
        (".phlo/observatory", 0o700),
        (".phlo/uploads", 0o700),
        # Editors that packages add to Observatory keep their drafts here.
        (".phlo/editors", 0o700),
        ("contracts/uploads", 0o700),
        ("workflows/uploads", 0o700),
        # Source workflow files written from the Sources page. Project source, so readable.
        ("workflows/ingestion", 0o755),
        ("workflows/schemas", 0o755),
        ("tests", 0o755),
        # Observatory notebooks: the files, their saved outputs and run history,
        # and the dbt models promoted from them. Project source, so readable.
        (".phlo/notebook-outputs", 0o700),
        (".phlo/notebook-runs", 0o700),
        ("notebooks", 0o755),
        ("workflows/transforms/dbt/models/notebooks", 0o755),
        # The generated preview Trino's certificate and passwords.
        (".phlo/query-preview", 0o700),
    ):
        _make_private_directory(root, relative, mode)


def _make_private_directory(root: Path, relative: str, mode: int) -> None:
    path = root / relative
    if any(parent.is_symlink() for parent in (path, path.parent)):
        raise ValueError(f"Writable bind must not follow a symlink: {relative}")
    path.mkdir(mode=mode, parents=True, exist_ok=True)
