"""Writable bind directories a service needs before its container starts.

Docker creates a missing bind source as root, which the non-root service then
cannot write, and a bind declared with ``create_host_path: false`` fails
outright. ``phlo services init``/``start`` and the one-off containers ``phlo
upgrade`` runs create them first.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from phlo.capabilities.model_promotion import (
    NO_NOTEBOOK_MODELS_DIR,
    NOTEBOOK_MODELS_ENV,
    check_directory,
)
from phlo.config.layout import env_defaults_path


def notebook_models_dir(phlo_dir: Path) -> str:
    """Return the folder the API mounts for promoted notebook models.

    ``phlo services init`` writes it to the generated defaults env file (from
    the project's transformation provider); an empty placeholder otherwise.
    """
    path = env_defaults_path(phlo_dir)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return NO_NOTEBOOK_MODELS_DIR
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == NOTEBOOK_MODELS_ENV:
            value = value.strip().strip("'\"")
            if not value or value == NO_NOTEBOOK_MODELS_DIR:
                return NO_NOTEBOOK_MODELS_DIR
            return check_directory(value)
    return NO_NOTEBOOK_MODELS_DIR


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
        # Models promoted from notebooks go to the transformation provider's folder.
        (notebook_models_dir(phlo_dir), 0o755),
        # The generated preview Trino's certificate and passwords.
        (".phlo/query-preview", 0o700),
    ):
        _make_private_directory(root, relative, mode)


def _make_private_directory(root: Path, relative: str, mode: int) -> None:
    path = root / relative
    if any(parent.is_symlink() for parent in (path, path.parent)):
        raise ValueError(f"Writable bind must not follow a symlink: {relative}")
    path.mkdir(mode=mode, parents=True, exist_ok=True)
