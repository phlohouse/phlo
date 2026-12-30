"""Where a project keeps the files of each domain.

A domain is everything about one topic, and has one folder::

    domains/shop/
        schemas.py    what its loaded tables must look like
        ingest/       loads
        transform/    SQL models
        checks/       checks on its tables
        metrics/      metrics and dimensions
        reports/      reports
        exports/      files it sends to others

``ingest`` and ``transform`` are its pipeline, and the rest is how its data is checked and
used. A project needs only
the folders it has files for. ``domains/shared/`` holds what belongs to no single domain, so
that folder's name says nothing about a table.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Generator

DOMAINS = "domains"
SHARED = "shared"

SCHEMAS = "schemas.py"
INGEST = "ingest"
TRANSFORM = "transform"
CHECKS = "checks"
METRICS = "metrics"
REPORTS = "reports"
EXPORTS = "exports"
PARTS = (INGEST, TRANSFORM, CHECKS, METRICS, REPORTS, EXPORTS)

_importing: ContextVar[str | None] = ContextVar("phlo_domain_folder", default=None)


def refuse_old_layout(root: Path) -> None:
    """Stop for a project whose code is still in ``workflows/``, which phlo no longer reads.

    Raises PhloConfigError. Without it, the project would only seem to have no assets.
    """
    if next((root / "workflows").rglob("*.py"), None) is not None:
        raise PhloConfigError(
            message="This project keeps its code in workflows/, which phlo no longer reads",
            suggestions=[
                "See what would move to a folder for each domain: phlo migrate domains",
                "Then move it: phlo migrate domains --write",
                "If your phlo has no such command: uvx --python 3.14 --from "
                "'phlo @ git+https://github.com/phlohouse/phlo' phlo migrate domains --write",
            ],
        )


def folder_name(domain: str | None) -> str:
    """The folder of a domain that people call ``domain``: Online shop is ``online_shop``."""
    return re.sub(r"[^a-z0-9]+", "_", (domain or "").lower()).strip("_") or SHARED


def part_of(domain: str | None, part: str) -> Path:
    """The folder of one part of a domain, from the project's root."""
    return Path(DOMAINS) / folder_name(domain) / part


def folders_of(root: Path, part: str) -> list[Path]:
    """Every domain's folder for ``part`` that exists, by name."""
    home = root / DOMAINS
    return sorted(folder for folder in home.glob(f"*/{part}") if folder.is_dir())


def is_part(path: str | PurePath, part: str) -> bool:
    """Whether ``path``, from the project's root, is in some domain's folder for ``part``."""
    parts = PurePath(path).parts
    return len(parts) > 3 and parts[0] == DOMAINS and parts[2] == part


def folder_of(path: str | PurePath) -> str | None:
    """The domain folder that ``path`` is in, from the project's root or as a whole path."""
    parts = PurePath(path).parts
    if DOMAINS not in parts:
        return None
    at = parts.index(DOMAINS)
    # A file directly in domains/ is in no domain's folder.
    return parts[at + 1] if len(parts) > at + 2 else None


@contextmanager
def importing(path: Path, domains_path: Path) -> Generator[None]:
    """While the module at ``path`` runs, what it declares is in its folder's domain."""
    parts = path.relative_to(domains_path).parts
    token = _importing.set(parts[0] if len(parts) > 1 else None)
    try:
        yield
    finally:
        _importing.reset(token)


def folder_being_imported() -> str | None:
    """The domain folder of the module that is being imported now."""
    return _importing.get()


__all__ = [
    "CHECKS",
    "DOMAINS",
    "EXPORTS",
    "INGEST",
    "METRICS",
    "PARTS",
    "REPORTS",
    "SCHEMAS",
    "SHARED",
    "TRANSFORM",
    "folder_being_imported",
    "folder_name",
    "folder_of",
    "folders_of",
    "importing",
    "is_part",
    "part_of",
]
