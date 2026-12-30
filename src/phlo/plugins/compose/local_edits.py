"""Find hand edits to generated files that a forced regeneration would replace.

``phlo services init --force`` rewrites every generated service file from the
installed packages. A file whose content no longer matches the digest recorded
when phlo last wrote it (``.phlo/upgrade-baseline.json``, following provider
rewrites) was edited by hand, and that edit would silently disappear (#1538).
This module finds those files, keeps a copy of each, and says how to make the
change survive: the phlo.yaml setting a service declares for the changed line
(``file_settings`` in its ``service.yaml``), or a project file override.
"""

from __future__ import annotations

import difflib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from phlo.operations.generated_stack import BASELINE, apply_rewrites, digest

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.plugins.compose.service_files import ServiceFilePlan
    from phlo.plugins.discovery._service_definition import ServiceDefinition

KEPT_DIR = "replaced-edits"
_SHOWN_LINES = 5


@dataclass(frozen=True)
class LocalEdit:
    """One generated file whose hand edit regeneration would replace."""

    path: str  # relative to .phlo
    service: str | None
    edited_lines: tuple[str, ...]
    settings: tuple[tuple[str, str], ...] = field(default_factory=tuple)


def _recorded(phlo_dir: Path) -> dict[str, str | None]:
    path = phlo_dir / BASELINE
    try:
        files = json.loads(path.read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError):
        return {}
    if not isinstance(files, dict):
        return {}
    try:
        return apply_rewrites(phlo_dir.parent, files)
    except ValueError:
        return dict(files)


def _owners(services: Iterable[ServiceDefinition]) -> dict[str, ServiceDefinition]:
    owners: dict[str, ServiceDefinition] = {}
    for service in services:
        for spec in [*(service.files or []), *service.tls.get("files", [])]:
            dest = spec.get("dest") if isinstance(spec, Mapping) else None
            if isinstance(dest, str):
                owners.setdefault(dest, service)
    return owners


def _setting_name(line: str) -> str:
    for separator in ("=", ":"):
        if separator in line:
            return line.split(separator, 1)[0].strip()
    return line.strip()


def find_local_edits(
    phlo_dir: Path, plan: ServiceFilePlan, services: Iterable[ServiceDefinition]
) -> list[LocalEdit]:
    """Generated files in ``plan`` that were edited since phlo wrote them.

    A file without a recorded digest, or whose edit matches what regeneration
    writes anyway, is not reported.
    """
    recorded = _recorded(phlo_dir)
    if not recorded:
        return []
    owners = _owners(services)
    edits: list[LocalEdit] = []
    for relative, (source, content) in sorted(plan.files.items()):
        expected = recorded.get(f".phlo/{relative}")
        dest = phlo_dir / relative
        if expected is None or not dest.is_file() or dest.is_symlink():
            continue
        current = dest.read_bytes()
        if digest(current) == expected:
            continue
        generated = content if content is not None else source.read_bytes()
        if current == generated:
            continue
        current_lines = current.decode("utf-8", "replace").splitlines()
        generated_lines = generated.decode("utf-8", "replace").splitlines()
        edited = tuple(
            line[1:]
            for line in difflib.unified_diff(generated_lines, current_lines, lineterm="", n=0)
            if line.startswith("+") and not line.startswith("+++") and line[1:].strip()
        )
        service = owners.get(relative)
        declared = (service.file_settings or {}).get(relative, {}) if service else {}
        settings = tuple(
            dict.fromkeys(
                (name, declared[name])
                for name in (_setting_name(line) for line in edited)
                if name in declared
            )
        )
        edits.append(
            LocalEdit(
                path=relative,
                service=service.name if service else None,
                edited_lines=edited,
                settings=settings,
            )
        )
    return edits


def keep_copies(phlo_dir: Path, edits: Iterable[LocalEdit]) -> Path | None:
    """Copy each edited file under ``.phlo/replaced-edits/<UTC time>/``; return that folder."""
    edits = list(edits)
    if not edits:
        return None
    folder = phlo_dir / KEPT_DIR / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for edit in edits:
        target = folder / edit.path
        target.parent.mkdir(parents=True, exist_ok=True)
        source = phlo_dir / edit.path
        target.write_bytes(source.read_bytes())
        target.chmod(source.stat().st_mode & 0o777)
    return folder


def describe(edits: Iterable[LocalEdit], kept: Path | None, project_root: Path) -> list[str]:
    """Warning lines for the edits regeneration replaced, with how to keep them."""
    edits = list(edits)
    if not edits:
        return []
    lines = [
        f"Warning: regenerating replaced {len(edits)} hand-edited file(s) with phlo's version:"
    ]
    for edit in edits:
        lines.append(f"  .phlo/{edit.path}")
        shown = edit.edited_lines[:_SHOWN_LINES]
        lines.extend(f"      your line: {line}" for line in shown)
        if len(edit.edited_lines) > len(shown):
            lines.append(f"      ... and {len(edit.edited_lines) - len(shown)} more")
        for name, setting in edit.settings:
            lines.append(f"      {name} is set by {setting} in phlo.yaml")
        if not edit.settings and edit.service:
            lines.append(
                "      To keep it, add a file override in phlo.yaml: "
                f"infrastructure.services.{edit.service}.files.{edit.path} "
                "(source: <your file>, mode: replace)"
            )
    if kept is not None:
        lines.append(f"Your edited versions are kept in {kept.relative_to(project_root)}/.")
    return lines
