"""Where a load got to, kept so that rows which were never published are read again.

A load that remembers its place, such as a dlt source with ``dlt.sources.incremental``
or a files source, keeps it in a small file under ``.phlo/state``. A
write-audit-publish run writes its rows on a branch of its own, and readers get them
only if the run is published. Until then its place waits in ``unpublished/`` beside that
file, and other runs start from the published place, since the table they write to
does not hold the rows either. The first load after the run was published takes its place over.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities.refs import is_owned_ref, is_wap_ref
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from pathlib import Path

_FOLDER = "unpublished"


def _waiting(path: Path, ref: str) -> Path:
    return path.parent / _FOLDER / f"{path.stem}@{ref}{path.suffix}"


def _published(folder: Path, project_root: Path) -> list[Path]:
    """The waiting places in ``folder`` whose runs were published since, oldest first."""
    evidence = WapEvidence(project_root)
    published = []
    for item in (folder / _FOLDER).glob("*@*"):
        ref = item.stem.rpartition("@")[2]
        if is_wap_ref(ref) and not evidence.is_unpublished(ref):
            published.append(item)
    return sorted(published, key=lambda item: item.stat().st_mtime_ns)


def position_to_read(path: Path, ref: str | None, project_root: Path) -> Path:
    """The file with the place that a load writing to ``ref`` starts from.

    ``path`` is the load's own file. The file returned may not exist.
    """
    for item in _published(path.parent, project_root):
        if item.name.rpartition("@")[0] == path.stem:
            item.replace(path)
    if ref is not None and is_owned_ref(ref) and (own := _waiting(path, ref)).exists():
        return own
    return path


def position_to_write(path: Path, ref: str | None) -> Path:
    """The file that keeps the place of a load that wrote to ``ref``."""
    return _waiting(path, ref) if ref is not None and is_owned_ref(ref) else path


def published_positions(folder: Path, project_root: Path) -> list[Path]:
    """Every file in ``folder`` that keeps a place which holds for the live tables."""
    return [
        *sorted(path for path in folder.glob("*.json") if path.is_file()),
        *_published(folder, project_root),
    ]


__all__ = ["position_to_read", "position_to_write", "published_positions"]
